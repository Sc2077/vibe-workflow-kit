#!/usr/bin/env python3
"""跨 Agent 通用安装器：从 GitHub 按 tag 安装 vibe-workflow-kit 入口。

用法（任何终端、任何 Agent 对话中均可执行）:
  curl -fsSL https://raw.githubusercontent.com/Sc2077/vibe-workflow-kit/v1.3.1/scripts/install.py -o install.py
  python install.py --from https://github.com/Sc2077/vibe-workflow-kit --version v1.3.1 [--agent auto] [--force]

做的事:
  1. 按不可变 tag 下载 kit 到 ~/.vibe-workflow/cache/<version>/（可选 sha256 校验）；
  2. 探测本机/当前项目已使用的 Agent，写入对应的 Skill/规则/Hook 入口（默认不覆盖已有入口；
     --force 仅刷新 kit 自己安装的 Skill/规则文件，Hook 条目始终合并去重）；
  3. 提示下一步在目标项目运行 workflow_init.py --auto-detect。

不触碰目标项目的业务代码、文档、状态与 .env。
"""
import hashlib
import json
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

CACHE_ROOT = Path.home() / ".vibe-workflow" / "cache"
HOOK_SUBCOMMANDS = {
    "SessionStart": "session-start",
    "UserPromptSubmit": "user-prompt",
    "PreToolUse": "pre-write",
}
HOOK_MATCHERS = {"PreToolUse": "Write|Edit|MultiEdit|NotebookEdit"}


def hook_events(root):
    """Hook 命令必须用项目内绝对路径：WorkBuddy/Qoder 执行 hook 时 cwd 不一定是项目根。"""
    gate = (Path(root).resolve() / "scripts" / "workflow_gate.py").as_posix()
    events = {}
    for event, sub in HOOK_SUBCOMMANDS.items():
        spec = {"command": 'python "%s" %s' % (gate, sub)}
        if event in HOOK_MATCHERS:
            spec["matcher"] = HOOK_MATCHERS[event]
        events[event] = spec
    return events


def parse_args(argv):
    opts = {"repo": None, "version": "v1.3.1", "agent": "auto", "sha256": None, "target": None, "force": False}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--force":
            opts["force"] = True
            i += 1
        elif a == "--from" and i + 1 < len(argv):
            opts["repo"] = argv[i + 1].strip().rstrip("/")
            i += 2
        elif a in ("--version", "--agent", "--sha256", "--target") and i + 1 < len(argv):
            opts[a[2:].replace("-", "_")] = argv[i + 1]
            i += 2
        elif a in ("-h", "--help"):
            print(__doc__)
            raise SystemExit(0)
        else:
            raise SystemExit("未知参数或缺少值: %s" % a)
    if not opts["repo"]:
        raise SystemExit("必须提供 --from <GitHub 仓库地址>")
    return opts


def repo_slug(url):
    parts = url.replace("https://", "").replace("http://", "").strip("/").split("/")
    if len(parts) < 2:
        raise SystemExit("无法解析仓库地址: %s" % url)
    return "%s/%s" % (parts[-2], parts[-1])


def fetch_kit(slug, version, expected_sha):
    dest = CACHE_ROOT / version.lstrip("v")
    if (dest / "scripts" / "workflow_gate.py").exists():
        print("使用本地缓存: %s" % dest)
        return dest
    urls = [
        "https://codeload.github.com/%s/zip/refs/tags/%s" % (slug, version),
        "https://github.com/%s/archive/refs/tags/%s.tar.gz" % (slug, version),
    ]
    last_err = None
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        archive = tmp / "kit"
        for url in urls:
            try:
                urllib.request.urlretrieve(url, archive)
                break
            except Exception as exc:
                last_err = exc
        else:
            raise SystemExit("下载失败（检查网络/tag 是否存在）: %s" % last_err)
        if expected_sha:
            actual = hashlib.sha256(archive.read_bytes()).hexdigest()
            if actual.lower() != expected_sha.lower():
                raise SystemExit("SHA-256 校验失败: 期望 %s，实际 %s" % (expected_sha, actual))
        extract = tmp / "extract"
        extract.mkdir()
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(extract)
        elif tarfile.is_tarfile(archive):
            with tarfile.open(archive) as tf:
                tf.extractall(extract)
        else:
            raise SystemExit("下载内容不是 zip/tar 归档")
        tops = [p for p in extract.iterdir() if p.is_dir()]
        if not tops:
            raise SystemExit("归档内容为空")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(tops[0], dest)
    print("已下载并缓存: %s" % dest)
    return dest


def merge_hooks(path, root):
    """归一化已有的 workflow_gate hook：修正相对路径、去除重复条目。"""
    desired = hook_events(root)
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            print("  跳过 %s（JSON 解析失败: %s）" % (path, exc))
            return
    hooks = data.setdefault("hooks", {})
    for event, spec in desired.items():
        entries = hooks.setdefault(event, [])
        kept = []
        matched = 0
        for entry in entries:
            hs = entry.get("hooks") or []
            if not any("workflow_gate.py" in (h.get("command") or "") for h in hs):
                kept.append(entry)
                continue
            matched += 1
            if matched > 1:
                continue
            for h in hs:
                if "workflow_gate.py" in (h.get("command") or ""):
                    h["command"] = spec["command"]
                    h["timeout"] = 30
            if spec.get("matcher"):
                entry["matcher"] = spec["matcher"]
            kept.append(entry)
        if matched == 0:
            entry = {}
            if spec.get("matcher"):
                entry["matcher"] = spec["matcher"]
            entry["hooks"] = [{"type": "command", "command": spec["command"], "timeout": 30}]
            kept.append(entry)
        hooks[event] = kept
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("  已合并 hooks: %s" % path)


def detect_agents(root, want):
    if want != "auto":
        return [a.strip() for a in want.split(",") if a.strip()]
    found = []
    if (Path.home() / ".workbuddy").exists() or (root / ".workbuddy").exists():
        found.append("workbuddy")
    if (Path.home() / ".claude").exists() or (root / "CLAUDE.md").exists():
        found.append("claude")
    if (Path.home() / ".qoder").exists() or (root / ".qoder").exists():
        found.append("qoder")
    if (Path.home() / ".cursor").exists() or (root / ".cursor").exists():
        found.append("cursor")
    return found or ["agents-md"]


def install_entries(cache, root, agents, force=False):
    skill_src = cache / "skills" / "vibe-workflow" / "SKILL.md"
    for agent in agents:
        if agent in ("workbuddy", "claude"):
            dst = Path.home() / (".workbuddy" if agent == "workbuddy" else ".claude") / "skills" / "vibe-workflow" / "SKILL.md"
            if skill_src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists() and not force:
                    print("  保留已有 Skill: %s（加 --force 可刷新）" % dst)
                else:
                    shutil.copyfile(skill_src, dst)
                    print("  %s Skill: %s" % ("已刷新" if dst.exists() else "已安装", dst))
            merge_hooks(root / (".workbuddy" if agent == "workbuddy" else ".claude") / "settings.json", root)
        elif agent == "qoder":
            merge_hooks(root / ".qoder" / "settings.json", root)
        elif agent == "cursor":
            tpl = cache / "adapters" / "cursor" / "vibe-workflow.mdc.tmpl"
            dst = root / ".cursor" / "rules" / "vibe-workflow.mdc"
            if tpl.exists() and (force or not dst.exists()):
                existed = dst.exists()
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(tpl, dst)
                print("  %s规则: %s" % ("已刷新" if existed else "已安装", dst))
        elif agent == "agents-md":
            print("  兜底模式：初始化会在项目根生成 AGENTS.md，无需平台 Skill")
        else:
            print("  未知 Agent: %s（仍会生成 AGENTS.md 兜底）" % agent)


def main(argv):
    opts = parse_args(argv)
    slug = repo_slug(opts["repo"])
    cache = fetch_kit(slug, opts["version"], opts["sha256"])
    root = Path(opts["target"] or Path.cwd()).resolve()
    agents = detect_agents(root, opts["agent"])
    print("探测到 Agent: %s" % ", ".join(agents))
    install_entries(cache, root, agents, force=opts["force"])
    init_py = cache / "scripts" / "workflow_init.py"
    print("\n安装完成。接下来在目标项目执行初始化（自动识别新/旧项目，零覆盖）：")
    print('  python "%s" --auto-detect --target "%s"' % (init_py.as_posix(), root.as_posix()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
