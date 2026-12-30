#!/usr/bin/env python3
"""把 vibe-workflow-kit 初始化到目标项目（新项目 / 已有项目通用）。

用法:
  python workflow_init.py --auto-detect [--target <项目根>] [--name <项目名>]
  python workflow_init.py --target <项目目录> --name <项目名> \
      --code-root src --frontend-root web [--seed-input path/to/req.md]

原则:
  - 零覆盖：任何已存在的目标文件都跳过并列入报告，绝不改写业务文档与源码；
  - 自动探测：识别空项目/已有代码/已初始化状态、源码根与已装 Agent；
  - 已初始化则直接提示运行 status，不重跑 init。
"""
import datetime
import json
import shutil
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

KIT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = KIT_ROOT / "templates"
ADAPTERS = KIT_ROOT / "adapters"
GATE_SRC = Path(__file__).resolve().parent / "workflow_gate.py"

CODE_HINTS = ["src", "app", "backend", "frontend", "web", "lib", "pkg", "server", "client"]
BUILD_HINTS = ["package.json", "pyproject.toml", "requirements.txt", "pom.xml", "build.gradle", "go.mod", "Cargo.toml"]


def parse_args(argv):
    opts = {
        "target": None,
        "name": None,
        "code_root": None,
        "frontend_root": None,
        "seed_input": None,
        "agent": "auto",
        "state_dir": "project",
        "auto_detect": True,
    }
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--auto-detect":
            opts["auto_detect"] = True
            i += 1
        elif a == "--no-auto-detect":
            opts["auto_detect"] = False
            i += 1
        elif a in ("--target", "--name", "--code-root", "--frontend-root", "--seed-input", "--agent", "--state-dir"):
            if i + 1 >= len(argv):
                raise SystemExit("缺少参数值: %s" % a)
            opts[a[2:].replace("-", "_")] = argv[i + 1]
            i += 2
        elif a in ("-h", "--help"):
            print(__doc__)
            raise SystemExit(0)
        else:
            raise SystemExit("未知参数: %s" % a)
    opts["target"] = Path(opts["target"] or Path.cwd()).resolve()
    opts["name"] = opts["name"] or opts["target"].name
    return opts


def render(text, mapping):
    for k, v in mapping.items():
        text = text.replace("{{%s}}" % k, v)
    return text


def detect(root, opts):
    """探测项目形态，返回 inferred 字典与冲突清单。"""
    has_code = any((root / h).exists() for h in CODE_HINTS + BUILD_HINTS)
    has_docs = (root / "docs").exists() or (root / "README.md").exists() or any(root.glob("*.md"))
    code_root = opts["code_root"]
    frontend_root = opts["frontend_root"]
    if opts["auto_detect"]:
        if not code_root:
            code_root = next((h for h in CODE_HINTS if (root / h).is_dir()), "src")
        if not frontend_root:
            frontend_root = "web" if (root / "web").is_dir() else ""
    code_root = (code_root or "src").strip("/")
    frontend_root = (frontend_root or "").strip("/")

    agents = []
    if opts["agent"] == "auto":
        if (Path.home() / ".workbuddy").exists() or (root / ".workbuddy").exists():
            agents.append("workbuddy")
        if (Path.home() / ".claude").exists() or (root / "CLAUDE.md").exists():
            agents.append("claude")
        if (root / ".qoder").exists() or (Path.home() / ".qoder").exists():
            agents.append("qoder")
        if (root / ".cursor").exists() or (Path.home() / ".cursor").exists():
            agents.append("cursor")
        if not agents:
            agents.append("agents-md")
    else:
        agents = [a.strip() for a in opts["agent"].split(",") if a.strip()]

    state_dir = opts["state_dir"].strip("/")
    conflict = []
    if state_dir != "project" and (root / "project").exists():
        conflict.append("project/ 已存在且与隔离目录 %s/ 不同；门禁脚本默认读取 project/，请先确认是否迁移旧目录" % state_dir)
    elif (root / "project").exists():
        for rel in ("project/project_state.yaml", "project/stage_graph.yaml", "project/gate_policy.yaml", "project/workflow.md"):
            if (root / rel).exists():
                conflict.append("已存在工作流文件: %s" % rel)
        others = [p.name for p in (root / "project").iterdir()]
        if others:
            conflict.append("project/ 非空（%s）；按零覆盖原则仅写入缺失文件，已有文件不改动" % ", ".join(sorted(others)[:8]))

    return {
        "has_code": has_code,
        "has_docs": has_docs,
        "code_root": code_root,
        "frontend_root": frontend_root,
        "agents": agents,
        "state_dir": state_dir,
        "conflicts": conflict,
    }


def write_new(path, text, created, skipped, root=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    label = path.relative_to(root).as_posix() if root else path.name
    if path.exists():
        skipped.append(label)
        return False
    path.write_text(text, encoding="utf-8")
    created.append(label)
    return True


def copy_new(src, dst, created, skipped):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        skipped.append(dst.name)
        return False
    shutil.copyfile(src, dst)
    created.append(dst.name)
    return True


def merge_json_hooks(path, desired):
    """向 {agent}/settings.json 合并 hooks，不覆盖既有条目。"""
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            return "跳过 %s（JSON 解析失败：%s）" % (path, exc)
    hooks = data.setdefault("hooks", {})
    for event, spec in desired.items():
        entries = hooks.setdefault(event, [])
        existing = [h.get("command") for e in entries for h in (e.get("hooks") or [])]
        if spec["command"] not in existing:
            entry = {}
            if spec.get("matcher"):
                entry["matcher"] = spec["matcher"]
            entry["hooks"] = [{"type": "command", "command": spec["command"], "timeout": 30}]
            entries.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return None


def install_agents(root, agents, mapping, created, notes):
    """按探测结果写入各 Agent 的入口与 Hook 配置。"""
    gate_cmd = lambda sub: 'python "scripts/workflow_gate.py" %s' % sub
    hook_events = {
        "SessionStart": {"command": gate_cmd("session-start")},
        "UserPromptSubmit": {"command": gate_cmd("user-prompt")},
        "PreToolUse": {"matcher": "Write|Edit|MultiEdit|NotebookEdit", "command": gate_cmd("pre-write")},
    }
    skill_src = KIT_ROOT / "skills" / "vibe-workflow" / "SKILL.md"
    for agent in agents:
        if agent == "workbuddy":
            dst = Path.home() / ".workbuddy" / "skills" / "vibe-workflow" / "SKILL.md"
            copy_new(skill_src, dst, created, notes)
            err = merge_json_hooks(root / ".workbuddy" / "settings.json", hook_events)
            if err:
                notes.append(err)
        elif agent == "claude":
            dst = Path.home() / ".claude" / "skills" / "vibe-workflow" / "SKILL.md"
            copy_new(skill_src, dst, created, notes)
            err = merge_json_hooks(root / ".claude" / "settings.json", hook_events)
            if err:
                notes.append(err)
        elif agent == "qoder":
            err = merge_json_hooks(root / ".qoder" / "settings.json", hook_events)
            if err:
                notes.append(err)
        elif agent == "cursor":
            tpl = ADAPTERS / "cursor" / "vibe-workflow.mdc.tmpl"
            if tpl.exists():
                write_new(root / ".cursor" / "rules" / "vibe-workflow.mdc",
                          render(tpl.read_text(encoding="utf-8"), mapping), created, notes, root)
        elif agent == "agents-md":
            notes.append("兜底模式：仅生成 AGENTS.md；每次写入/阶段操作前手动运行 python scripts/workflow_gate.py status")
        else:
            notes.append("未知 Agent 适配: %s（已保留 AGENTS.md 兜底）" % agent)


def main(argv):
    opts = parse_args(argv)
    root = opts["target"]
    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)
    if (root / "project" / "project_state.yaml").exists():
        print("该项目已初始化工作流（存在 project/project_state.yaml），未做任何改动。")
        print("请运行: python scripts/workflow_gate.py status  或  python scripts/upgrade_workflow.py --to <版本>")
        return 0
    if not (TEMPLATES / "agents.template.md").exists() or not GATE_SRC.exists():
        raise SystemExit("kit 资产不完整，找不到模板或 workflow_gate.py：%s" % KIT_ROOT)

    info = detect(root, opts)
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    mapping = {
        "PROJECT_NAME": opts["name"],
        "CODE_ROOT": info["code_root"],
        "FRONTEND_ROOT": info["frontend_root"],
        "UPDATED_AT": json.dumps(now),
    }
    created, skipped, notes = [], [], []
    if info["conflicts"]:
        notes.extend(info["conflicts"])

    for d in ("project/inputs", "project/prd", "project/contracts", "project/architecture",
              "project/plan", "project/specs", "project/tests", "reviews", "docs/bugs/candidates",
              "docs/bugs/entries", "scripts", "workflow/templates"):
        (root / d).mkdir(parents=True, exist_ok=True)
    if info["code_root"]:
        (root / info["code_root"]).mkdir(parents=True, exist_ok=True)
    if info["frontend_root"]:
        (root / info["frontend_root"]).mkdir(parents=True, exist_ok=True)

    for src_name, dst_rel in [
        ("project-workflow.template.md", "project/workflow.md"),
        ("stage-graph.template.yaml", "project/stage_graph.yaml"),
        ("gate-policy.template.yaml", "project/gate_policy.yaml"),
        ("project-state.template.yaml", "project/project_state.yaml"),
        ("agents.template.md", "AGENTS.md"),
    ]:
        write_new(root / dst_rel, render((TEMPLATES / src_name).read_text(encoding="utf-8"), mapping), created, skipped, root)

    copy_new(GATE_SRC, root / "scripts" / "workflow_gate.py", created, skipped)
    for tpl in sorted(TEMPLATES.glob("*.template.md")):
        copy_new(tpl, root / "workflow" / "templates" / tpl.name, created, skipped)
    bugs_readme = ADAPTERS / "bugs-README.md.tmpl"
    if bugs_readme.exists():
        copy_new(bugs_readme, root / "docs" / "bugs" / "README.md", created, skipped)

    if opts["seed_input"]:
        seed = Path(opts["seed_input"])
        if not seed.exists():
            raise SystemExit("seed 输入文件不存在: %s" % seed)
        copy_new(seed, root / "project" / "inputs" / "raw-requirements.md", created, skipped)

    install_agents(root, info["agents"], mapping, created, notes)

    print("初始化探测: 已有代码=%s | 已有文档=%s | 代码根=%s | Agent=%s"
          % (info["has_code"], info["has_docs"], info["code_root"], ", ".join(info["agents"])))
    print("新建 %d 项，跳过 %d 项（零覆盖）" % (len(created), len(skipped)))
    if notes:
        print("提示 / 冲突:")
        for n in notes:
            print("  - %s" % n)
    print("下一步: python scripts/workflow_gate.py status")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
