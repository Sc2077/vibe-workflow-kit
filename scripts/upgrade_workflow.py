#!/usr/bin/env python3
"""显式升级已接入项目的工作流资产（不重装、不重跑 init、不碰业务文档）。

用法:
  python upgrade_workflow.py --to v1.3.0 [--target <项目根>] [--kit <缓存目录>]

行为:
  - 跟随 .vibe-workflow-state-dir 指针定位隔离目录（project/ 或 workflow-state/ 等）；
  - 读取该目录下 project_state.yaml 的 kit_version，与目标版本对比；
  - 升级前备份工作流资产到 .vibe-workflow/backups/<旧版本>/；
  - 仅替换 kit 自身资产：scripts/workflow_gate.py、workflow/templates/*.md；
  - 绝不覆盖：业务源码、已有项目文档、阶段/冻结/审核记录、.env、data/、AGENTS.md、{隔离目录}/workflow.md；
  - 更新 kit_version 并写升级日志，支持按备份回滚。
"""
import datetime
import json
import re
import shutil
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

CACHE_ROOT = Path.home() / ".vibe-workflow" / "cache"


def resolve_state_dir(root):
    """跟随隔离目录指针，回退到 workflow-state / project；找不到返回 None。"""
    ptr = root / ".vibe-workflow-state-dir"
    candidates = []
    if ptr.exists():
        d = ptr.read_text(encoding="utf-8").strip().strip("/")
        if d:
            candidates.append(d)
    candidates += ["workflow-state", "project"]
    for d in candidates:
        if (root / d / "project_state.yaml").exists():
            return d
    return None


def parse_args(argv):
    opts = {"to": None, "target": None, "kit": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--to", "--target", "--kit") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
            i += 2
        elif a in ("-h", "--help"):
            print(__doc__)
            raise SystemExit(0)
        else:
            raise SystemExit("未知参数或缺少值: %s" % a)
    if not opts["to"]:
        raise SystemExit("必须提供 --to <目标版本，如 v1.3.0>")
    return opts


def read_kit_version(state_path):
    text = state_path.read_text(encoding="utf-8")
    m = re.search(r"^kit_version:\s*(\S+)", text, re.M)
    return m.group(1) if m else "0"


def set_kit_version(state_path, version):
    text = state_path.read_text(encoding="utf-8")
    new_text, n = re.subn(r"^kit_version:\s*\S+", "kit_version: %s" % version, text, count=1, flags=re.M)
    if n == 1:
        state_path.write_text(new_text, encoding="utf-8")


def log(root, line):
    p = root / ".vibe-workflow" / "upgrade.log"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write("%s %s\n" % (datetime.datetime.now().astimezone().isoformat(timespec="seconds"), line))


def main(argv):
    opts = parse_args(argv)
    root = Path(opts["target"] or Path.cwd()).resolve()
    state_dir = resolve_state_dir(root)
    if not state_dir:
        raise SystemExit("目标项目尚未初始化工作流，请先运行 workflow_init.py --auto-detect")
    state_path = root / state_dir / "project_state.yaml"
    owned_assets = ["scripts/workflow_gate.py",
                    "%s/project_state.yaml" % state_dir,
                    "%s/stage_graph.yaml" % state_dir,
                    "%s/gate_policy.yaml" % state_dir,
                    "%s/workflow.md" % state_dir,
                    "AGENTS.md"]

    current = read_kit_version(state_path)
    target = opts["to"].lstrip("v")
    if current == target:
        print("当前已是 kit_version=%s，无需升级。" % current)
        return 0

    kit = Path(opts["kit"]).resolve() if opts["kit"] else (CACHE_ROOT / target)
    gate_src = kit / "scripts" / "workflow_gate.py"
    if not gate_src.exists():
        raise SystemExit("找不到目标版本的 kit 资产: %s（请先运行 install.py --version v%s）" % (kit, target))

    backup = root / ".vibe-workflow" / "backups" / current
    backup.mkdir(parents=True, exist_ok=True)
    for rel in owned_assets:
        src = root / rel
        if src.is_file():
            dst = backup / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    print("已备份旧资产到: %s" % backup)

    changed = []
    dst_gate = root / "scripts" / "workflow_gate.py"
    shutil.copyfile(gate_src, dst_gate)
    changed.append("scripts/workflow_gate.py")

    tpl_src = kit / "workflow" / "templates"
    if not tpl_src.exists():
        tpl_src = kit / "templates"
    if tpl_src.exists():
        dst_tpl = root / "workflow" / "templates"
        dst_tpl.mkdir(parents=True, exist_ok=True)
        for f in sorted(tpl_src.glob("*.template.md")):
            shutil.copyfile(f, dst_tpl / f.name)
            changed.append("workflow/templates/%s" % f.name)

    set_kit_version(state_path, target)
    log(root, "upgrade %s -> %s (changed: %s; backup: %s)" % (current, target, ", ".join(changed), backup))
    print("已升级 kit_version: %s -> %s" % (current, target))
    print("仅更新 kit 资产 %d 项；业务文档/阶段状态/冻结记录/AGENTS.md/%s/workflow.md 均未改动。" % (len(changed), state_dir))
    print("回滚: 将 %s 下对应文件拷回原位，并把 kit_version 改回 %s。" % (backup, current))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
