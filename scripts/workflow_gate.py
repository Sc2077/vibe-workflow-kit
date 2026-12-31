#!/usr/bin/env python3
"""与具体 Agent 无关的阶段门禁脚本：CLI + Hook 入口。纯标准库，无第三方依赖。

CLI（在项目根目录执行）:
  python scripts/workflow_gate.py status
  python scripts/workflow_gate.py check-entry S5
  python scripts/workflow_gate.py enter S5
  python scripts/workflow_gate.py approve S1 --by user
  python scripts/workflow_gate.py advance
  python scripts/workflow_gate.py freeze prd
  python scripts/workflow_gate.py unfreeze prd --reason "需求变更 CR-01"
  python scripts/workflow_gate.py review-add S7 --file reviews/S7-r1.md --verdict PASS --open-blockers 0 --evidence reviews/manifest.txt
  python scripts/workflow_gate.py status --json
  python scripts/workflow_gate.py check-exit S6
  python scripts/workflow_gate.py override S5 --missing "S4 未批准" --reason "先搭骨架"
  python scripts/workflow_gate.py pending-add "PRD 待补隐私段"
  python scripts/workflow_gate.py pending-clear 1
  python scripts/workflow_gate.py pending-list
  python scripts/workflow_gate.py reset-project --name "项目名" --reason "重置原因"
  python scripts/workflow_gate.py rename-project --name "新项目名"
  python scripts/workflow_gate.py block S5 --reason "原因" / unblock S5
  python scripts/workflow_gate.py ensure-fields
  python scripts/workflow_gate.py policy-add code_roots web
  python scripts/workflow_gate.py finding-add RV-S7-01 --level P1 --title "..." --evidence "..."
  python scripts/workflow_gate.py finding-set RV-S7-01-P1-01 --status verified --evidence "..."
  python scripts/workflow_gate.py bug-add --title "..." --defect-type "..." --module "..." --path "..." --keywords "..."
  python scripts/workflow_gate.py bug-approve BUG-CAND-01 --by user
  python scripts/workflow_gate.py bug-supersede BUG-001 --reason "..."
  python scripts/workflow_gate.py bug-recall --paths "..." --module "..." --keywords "..."
  python scripts/workflow_gate.py manifest [--out reviews/manifest.txt]
  python scripts/workflow_gate.py check-update [--repo owner/name] [--timeout 5]

Hook 入口（由 .qoder/settings.json 调用，stdin 传 JSON）:
  session-start | user-prompt | pre-write
"""
import copy
import datetime
import fnmatch
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent


def _resolve_state_dir():
    """定位工作流隔离目录：优先指针文件，其次 workflow-state，最后 project。"""
    ptr = ROOT / ".vibe-workflow-state-dir"
    if ptr.exists():
        d = ptr.read_text(encoding="utf-8").strip().strip("/")
        if d and (ROOT / d / "project_state.yaml").exists():
            return d
    for d in ("workflow-state", "project"):
        if (ROOT / d / "project_state.yaml").exists():
            return d
    return "project"


STATE_DIR = _resolve_state_dir()
KIT_REPO = "Sc2077/vibe-workflow-kit"
KIT_VERSION = "1.2.0"
STATE_PATH = ROOT / STATE_DIR / "project_state.yaml"
GRAPH_PATH = ROOT / STATE_DIR / "stage_graph.yaml"
POLICY_PATH = ROOT / STATE_DIR / "gate_policy.yaml"
LOG_PATH = ROOT / ".qoder" / "logs" / "workflow_gate.log"
STATE_REL = "%s/project_state.yaml" % STATE_DIR
GRAPH_REL = "%s/stage_graph.yaml" % STATE_DIR
POLICY_REL = "%s/gate_policy.yaml" % STATE_DIR
FINDINGS_REL = "reviews/findings.yaml"
BUGS_DIR_REL = "docs/bugs"
BUGS_INDEX_REL = "docs/bugs/index.yaml"
PROTECTED = {STATE_REL, GRAPH_REL, POLICY_REL, FINDINGS_REL, BUGS_INDEX_REL}
VALID_STAGE_STATUSES = ("todo", "doing", "blocked", "review", "approved", "done")
VALID_FINDING_STATUSES = ("open", "fixed", "verified", "accepted_risk", "rejected")
# 封闭的停止原因与固定退出码：任何门禁拒绝都给出明确 STOP_REASON，不以含糊的「未完成」结束
STOP_REASONS = {
    "OK": 0,
    "GATE_UNMET": 1,
    "ENTRY_MISSING": 3,
    "CHECK_FAILED": 4,
    "EVIDENCE_INVALID": 5,
    "REVIEW_BLOCKED": 6,
    "PENDING_DOC_SYNC": 7,
    "HUMAN_GATE_REQUIRED": 8,
    "FREEZE_INVALID": 9,
    "DOC_SCHEMA_INVALID": 10,
    "MISSING_ARTIFACT": 11,
}
# 分类优先级：更具体的原因优先于笼统的 GATE_UNMET
_STOP_PATTERNS = [
    ("FREEZE_INVALID", ("冻结文件", "冻结项 ", "冻结检查清单被修改")),
    ("EVIDENCE_INVALID", ("证据", "report_sha256", "审核报告被修改")),
    ("CHECK_FAILED", ("冻结检查清单",)),
    ("REVIEW_BLOCKED", ("审核",)),
    ("HUMAN_GATE_REQUIRED", ("人工门",)),
    ("PENDING_DOC_SYNC", ("待同步文档",)),
    ("DOC_SCHEMA_INVALID", ("缺少需求编号", "缺少验收标准编号", "缺少 Given/When/Then", "缺少「明确不做项」", "规格缺少", "缺少同行", "AC 覆盖", "缺少 AC 覆盖")),
    ("MISSING_ARTIFACT", ("缺产物",)),
]


def norm_path(rel):
    """把配置里逻辑上的 project/... 映射到实际隔离目录。"""
    r = str(rel).replace("\\", "/")
    if STATE_DIR != "project" and r.startswith("project/"):
        return "%s/%s" % (STATE_DIR, r[len("project/"):])
    return r


def resolve_path(rel):
    return ROOT / norm_path(rel)


# --------------------------------------------------------------------------
# 嵌入式 YAML 子集：只覆盖本项目状态/规则文件用到的块映射、块列表与内联列表
# --------------------------------------------------------------------------
def _strip_comment(line):
    out = []
    q = None
    i = 0
    while i < len(line):
        ch = line[i]
        if q:
            out.append(ch)
            if ch == "\\" and q == '"' and i + 1 < len(line):
                out.append(line[i + 1])
                i += 2
                continue
            if ch == q:
                q = None
        else:
            if ch in ('"', "'"):
                q = ch
                out.append(ch)
            elif ch == "#":
                break
            else:
                out.append(ch)
        i += 1
    return "".join(out).rstrip()


def _split_top(s, sep=","):
    parts = []
    cur = []
    q = None
    depth = 0
    i = 0
    while i < len(s):
        ch = s[i]
        if q:
            cur.append(ch)
            if ch == "\\" and q == '"' and i + 1 < len(s):
                cur.append(s[i + 1])
                i += 2
                continue
            if ch == q:
                q = None
        elif ch in ('"', "'"):
            q = ch
            cur.append(ch)
        elif ch in "[{":
            depth += 1
            cur.append(ch)
        elif ch in "]}":
            depth -= 1
            cur.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return [p for p in parts if p != ""]


def _find_colon(s):
    q = None
    depth = 0
    for i, ch in enumerate(s):
        if q:
            if ch == q:
                q = None
        elif ch in ('"', "'"):
            q = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == ":" and depth == 0:
            if i + 1 == len(s) or s[i + 1] == " ":
                return i
    return -1


def _is_kv(s):
    return _find_colon(s) >= 0


def _split_kv(s):
    idx = _find_colon(s)
    if idx < 0:
        raise ValueError("not a key:value line: %r" % s)
    key = s[:idx].strip()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in ('"', "'"):
        key = key[1:-1]
    return key, s[idx + 1:].strip()


def _parse_scalar(s):
    s = s.strip()
    if s == "":
        return None
    if s == "{}":
        return {}
    if s == "[]":
        return []
    if s[0] == "[" and s[-1] == "]":
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(p) for p in _split_top(inner)]
    if s[0] == "{" and s[-1] == "}":
        inner = s[1:-1].strip()
        res = {}
        if inner:
            for p in _split_top(inner):
                k, v = _split_kv(p)
                res[k] = _parse_scalar(v)
        return res
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        if s[0] == '"':
            try:
                return json.loads(s)
            except Exception:
                return s[1:-1]
        return s[1:-1].replace("''", "'")
    low = s.lower()
    if low in ("null", "~", "none"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if re.fullmatch(r"-?\d+", s):
        try:
            return int(s)
        except Exception:
            pass
    if re.fullmatch(r"-?\d+\.\d+", s):
        try:
            return float(s)
        except Exception:
            pass
    return s


class MiniYAML:
    def __init__(self, text):
        self.lines = []
        for raw in text.splitlines():
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            line = _strip_comment(raw)
            if not line.strip():
                continue
            if "\t" in line[: len(line) - len(line.lstrip())]:
                raise ValueError("tab indentation is not supported in workflow yaml")
            indent = len(line) - len(line.lstrip(" "))
            self.lines.append((indent, line.strip()))
        self.i = 0

    def parse(self):
        if not self.lines:
            return {}
        return self._block(self.lines[0][0])

    def _block(self, indent):
        if self.i >= len(self.lines):
            return None
        content = self.lines[self.i][1]
        if content.startswith("- "):
            return self._list(indent)
        return self._map(indent)

    def _map(self, indent, target=None):
        res = {} if target is None else target
        while self.i < len(self.lines):
            ind, content = self.lines[self.i]
            if ind < indent:
                break
            if ind > indent:
                raise ValueError("unexpected indentation near: %s" % content)
            if content.startswith("- "):
                break
            key, val = _split_kv(content)
            self.i += 1
            if val == "":
                if self.i < len(self.lines) and self.lines[self.i][0] > ind:
                    res[key] = self._block(self.lines[self.i][0])
                else:
                    res[key] = None
            else:
                res[key] = _parse_scalar(val)
        return res

    def _list(self, indent):
        res = []
        while self.i < len(self.lines):
            ind, content = self.lines[self.i]
            if ind < indent:
                break
            if ind > indent:
                raise ValueError("unexpected indentation near: %s" % content)
            if not content.startswith("- "):
                break
            rest = content[2:].strip()
            if _is_kv(rest):
                item = {}
                key, val = _split_kv(rest)
                self.i += 1
                if val == "":
                    if self.i < len(self.lines) and self.lines[self.i][0] > ind:
                        item[key] = self._block(self.lines[self.i][0])
                    else:
                        item[key] = None
                else:
                    item[key] = _parse_scalar(val)
                while self.i < len(self.lines):
                    ni, nc = self.lines[self.i]
                    if ni <= ind:
                        break
                    if nc.startswith("- "):
                        raise ValueError("unexpected nested list near: %s" % nc)
                    k2, v2 = _split_kv(nc)
                    self.i += 1
                    if v2 == "":
                        if self.i < len(self.lines) and self.lines[self.i][0] > ni:
                            item[k2] = self._block(self.lines[self.i][0])
                        else:
                            item[k2] = None
                    else:
                        item[k2] = _parse_scalar(v2)
                res.append(item)
            elif rest == "":
                self.i += 1
                if self.i < len(self.lines) and self.lines[self.i][0] > ind:
                    res.append(self._block(self.lines[self.i][0]))
                else:
                    res.append(None)
            else:
                res.append(_parse_scalar(rest))
                self.i += 1
        return res


def _needs_quote(s):
    if s == "":
        return True
    if s.strip() != s:
        return True
    if s.lower() in ("true", "false", "null", "~", "none", "yes", "no", "on", "off"):
        return True
    if re.fullmatch(r"-?\d+(\.\d+)?", s):
        return True
    if s[0] in "-?:,[]{}#&*!|>'\"%@`":
        return True
    if ":" in s or " #" in s or "\n" in s or "\r" in s or "\t" in s:
        return True
    return False


def _fmt(v):
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    return json.dumps(s, ensure_ascii=False) if _needs_quote(s) else s


def _dump_map(d, indent, out):
    pad = " " * indent
    for k, v in d.items():
        key = str(k)
        if isinstance(v, dict):
            if v:
                out.append("%s%s:" % (pad, key))
                _dump_map(v, indent + 2, out)
            else:
                out.append("%s%s: {}" % (pad, key))
        elif isinstance(v, list):
            if v:
                out.append("%s%s:" % (pad, key))
                _dump_list(v, indent + 2, out)
            else:
                out.append("%s%s: []" % (pad, key))
        else:
            out.append("%s%s: %s" % (pad, key, _fmt(v)))


def _dump_list(lst, indent, out):
    pad = " " * indent
    for item in lst:
        if isinstance(item, dict) and item:
            first = True
            for k, v in item.items():
                prefix = "%s- " % pad if first else "%s  " % pad
                first = False
                if isinstance(v, dict):
                    if v:
                        out.append("%s%s:" % (prefix, k))
                        _dump_map(v, indent + 4, out)
                    else:
                        out.append("%s%s: {}" % (prefix, k))
                elif isinstance(v, list):
                    if v:
                        out.append("%s%s:" % (prefix, k))
                        _dump_list(v, indent + 4, out)
                    else:
                        out.append("%s%s: []" % (prefix, k))
                else:
                    out.append("%s%s: %s" % (prefix, k, _fmt(v)))
        else:
            out.append("%s- %s" % (pad, _fmt(item)))


def yaml_load(text):
    data = MiniYAML(text).parse()
    return data if data is not None else {}


def yaml_dump(data):
    out = []
    _dump_map(data, 0, out)
    return "\n".join(out) + "\n"


def read_yaml(path):
    if not path.exists():
        return None
    return yaml_load(path.read_text(encoding="utf-8"))


def write_yaml(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml_dump(data), encoding="utf-8")


# --------------------------------------------------------------------------
# 状态 / 规则读取
# --------------------------------------------------------------------------
def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def log_line(msg):
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write("%s %s\n" % (now_iso(), msg))
    except Exception:
        pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_state():
    return read_yaml(STATE_PATH) or {}


def _refresh_gates(st):
    gates = st.get("gates")
    if not isinstance(gates, dict):
        gates = {}
        st["gates"] = gates
    gates["last_checked_at"] = now_iso()
    for fname, fstate in (st.get("freezes") or {}).items():
        if not isinstance(fstate, dict):
            continue
        frozen = bool(fstate.get("frozen"))
        ok = frozen
        if frozen:
            hashes = fstate.get("sha256") or {}
            for rel in fstate.get("paths") or []:
                p = resolve_path(rel)
                if not p.exists() or hashes.get(rel) != sha256_file(p):
                    ok = False
                    break
        gates[fname + "_frozen"] = ok


def save_state(st):
    st["updated_at"] = now_iso()
    _refresh_gates(st)
    write_yaml(STATE_PATH, st)


def load_graph():
    return read_yaml(GRAPH_PATH) or {}


def load_policy():
    return read_yaml(POLICY_PATH) or {}


def stage_name(graph, stage):
    node = (graph.get("stages") or {}).get(stage) or {}
    return node.get("name", stage)


def status_of(st, stage):
    return ((st.get("stages") or {}).get(stage) or {}).get("status", "todo")


def set_status(st, stage, value):
    if value not in VALID_STAGE_STATUSES:
        raise ValueError("非法阶段状态: %r（允许: %s）" % (value, ", ".join(VALID_STAGE_STATUSES)))
    stages = st.setdefault("stages", {})
    node = stages.get(stage)
    if node is None or not isinstance(node, dict):
        node = {}
        stages[stage] = node
    node["status"] = value


def _active_status(stage):
    return "review" if stage == "S7" else "doing"


# --------------------------------------------------------------------------
# 门禁检查
# --------------------------------------------------------------------------
def freeze_paths(graph, fname):
    fnode = (graph.get("freezes") or {}).get(fname) or {}
    return list(fnode.get("paths") or [])


def _freeze_checks_digest(graph, fname):
    """把关联阶段声明的冻结检查清单摘要绑定到冻结项：清单变更必须 unfreeze 后重走。"""
    cmds = []
    for sid, node in sorted((graph.get("stages") or {}).items()):
        if fname in (node.get("freezes") or []) and node.get("checks"):
            for c in node["checks"]:
                cmds.append("%s: %s" % (sid, c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)))
    if not cmds:
        return None
    return hashlib.sha256("\n".join(cmds).encode("utf-8")).hexdigest()


def freeze_problems(graph, st, fname):
    problems = []
    fstate = (st.get("freezes") or {}).get(fname) or {}
    paths = fstate.get("paths") or freeze_paths(graph, fname)
    if not fstate.get("frozen"):
        return ["冻结项 %s 尚未冻结" % fname]
    hashes = fstate.get("sha256") or {}
    for rel in paths:
        p = resolve_path(rel)
        if not p.exists() or p.stat().st_size == 0:
            problems.append("冻结文件缺失: %s" % rel)
            continue
        if hashes.get(rel) != sha256_file(p):
            problems.append("冻结文件被修改（hash 不一致）: %s，需 unfreeze 后重走流程" % rel)
    digest = _freeze_checks_digest(graph, fname)
    recorded = fstate.get("checks_sha256")
    if recorded and recorded != digest:
        problems.append("冻结检查清单被修改（hash 不一致）: %s，需 unfreeze 后重走流程" % fname)
    elif digest and not recorded:
        problems.append("冻结项 %s 缺少 checks_sha256，需重新 freeze 绑定检查清单" % fname)
    return problems


def effective_graph(st, graph):
    """按 profile 裁剪阶段、产物与冻结项；只返回内存副本，不改写磁盘配置。"""
    profile = (st or {}).get("profile") or (graph or {}).get("profile") or "standard"
    pconf = ((graph or {}).get("profiles") or {}).get(profile) or {}
    skip = set(pconf.get("skip_stages") or [])
    skip_arts = pconf.get("skip_artifacts") or {}
    skip_fz = set(pconf.get("skip_freezes") or [])
    g = copy.deepcopy(graph or {})
    stages = g.get("stages") or {}
    nxt = g.get("next") or {}
    if skip:
        for s in list(nxt.keys()):
            cur = nxt[s]
            seen = set()
            while cur in skip and cur not in seen:
                seen.add(cur)
                cur = nxt.get(cur)
            nxt[s] = cur
        for sid, node in stages.items():
            if sid in skip:
                continue
            reqs = []
            stack = list(reversed(node.get("requires") or []))
            seen = set()
            while stack:
                r = stack.pop()
                if r in seen:
                    continue
                seen.add(r)
                if r in skip:
                    stack.extend(reversed((stages.get(r) or {}).get("requires") or []))
                elif r not in reqs:
                    reqs.append(r)
            node["requires"] = reqs
        for s in skip:
            stages.pop(s, None)
            nxt.pop(s, None)
    for sid, node in stages.items():
        if skip_arts.get(sid):
            rm = set(skip_arts[sid])
            node["artifacts"] = [a for a in (node.get("artifacts") or []) if a not in rm]
        if skip_fz:
            node["freezes"] = [f for f in (node.get("freezes") or []) if f not in skip_fz]
    if skip_fz:
        freezes = g.get("freezes") or {}
        for f in skip_fz:
            freezes.pop(f, None)
    return g


_SHELL_META = set(";|&<>$`\n\r")


def _run_stage_checks(stage, graph):
    """执行阶段冻结检查清单：固定 argv、不经 shell，任何一条失败即阻断。"""
    node = (graph.get("stages") or {}).get(stage) or {}
    checks = node.get("checks") or []
    if not checks:
        return []
    policy = load_policy()
    try:
        timeout = int(policy.get("check_timeout") or 600)
    except Exception:
        timeout = 600
    problems = []
    for item in checks:
        if isinstance(item, list):
            argv = [str(x) for x in item]
            cmd = " ".join(argv)
        else:
            cmd = str(item).strip()
            if any(c in cmd for c in _SHELL_META):
                problems.append("冻结检查清单不允许 shell 元字符: %s" % cmd)
                continue
            try:
                argv = shlex.split(cmd)
            except ValueError as exc:
                problems.append("冻结检查清单解析失败: %s (%s)" % (cmd, exc))
                continue
        if not argv:
            continue
        try:
            res = subprocess.run(argv, cwd=str(ROOT), shell=False, capture_output=True,
                                 text=True, timeout=timeout, errors="replace")
        except FileNotFoundError:
            problems.append("冻结检查清单命令不存在: %s" % cmd)
            continue
        except subprocess.TimeoutExpired:
            problems.append("冻结检查清单超时（%ss）: %s" % (timeout, cmd))
            continue
        except Exception as exc:
            problems.append("冻结检查清单执行异常: %s (%s)" % (cmd, exc))
            continue
        if res.returncode != 0:
            tail = ((res.stderr or "") + "\n" + (res.stdout or "")).strip().splitlines()
            tail = " | ".join(tail[-3:])[:300]
            problems.append("冻结检查清单失败: %s (exit=%s)%s" % (cmd, res.returncode, (" | " + tail) if tail else ""))
    return problems


def _evidence_problems(stage, st, graph):
    """审核结论绑定报告与证据 sha256：事后修改或缺失证据即让门禁失效。"""
    node = (graph.get("stages") or {}).get(stage) or {}
    if not node.get("needs_review"):
        return []
    rv = (st.get("reviews") or {}).get("latest") or {}
    if not rv:
        return []
    req = ((load_policy().get("required_evidence") or {}).get(stage) or [])
    # 升级前的历史审核记录没有 evidence_bound 标记：默认静默兼容，
    # 显式配置 required_evidence 时才要求用当前版本重新 review-add 绑定证据。
    if not rv.get("evidence_bound"):
        return ["审核记录未绑定证据哈希，请用当前版本重新 review-add"] if req else []
    problems = []
    rep = rv.get("report") or ""
    rsha = rv.get("report_sha256")
    rp = resolve_path(rep) if rep else None
    if not rep or rp is None or not rp.exists() or rp.stat().st_size == 0:
        problems.append("审核报告文件缺失: %s" % rep)
    elif not rsha:
        problems.append("审核记录缺少 report_sha256（证据未绑定），请用当前版本重新 review-add")
    elif sha256_file(rp) != rsha:
        problems.append("审核报告被修改（hash 不一致）: %s，证据链已失效" % rep)
    paths = set()
    for item in rv.get("evidence") or []:
        if not isinstance(item, dict):
            problems.append("审核证据记录格式无效: %r" % item)
            continue
        rel = str(item.get("path") or "")
        digest = item.get("sha256")
        paths.add(rel)
        p = resolve_path(rel)
        if not rel or not p.exists() or p.stat().st_size == 0:
            problems.append("审核证据缺失: %s" % rel)
        elif not digest:
            problems.append("审核证据缺少 sha256: %s" % rel)
        elif sha256_file(p) != digest:
            problems.append("审核证据被修改（hash 不一致）: %s，证据链已失效" % rel)
    for rel in req:
        if rel not in paths:
            problems.append("审核缺少必需证据: %s（请 review-add --evidence %s）" % (rel, rel))
    return problems


def classify_problems(problems):
    """把任意缺口文本归入封闭的 STOP_REASONS 集合，返回 (reason, exit_code)。"""
    if not problems:
        return "OK", STOP_REASONS["OK"]
    text = " ".join(str(p) for p in problems)
    for reason, keys in _STOP_PATTERNS:
        if any(k in text for k in keys):
            return reason, STOP_REASONS[reason]
    return "GATE_UNMET", STOP_REASONS["GATE_UNMET"]


def _stop_line(problems):
    reason, code = classify_problems(problems)
    return "STOP_REASON=%s exit=%d" % (reason, code), code


def _doc_schema_problems(stage, st, graph):
    """轻量结构校验：确保 R→AC→T→覆盖 追溯链不被空壳或外来同名产物架空。"""
    profile = (st or {}).get("profile") or (graph or {}).get("profile") or "standard"
    pconf = ((graph or {}).get("profiles") or {}).get(profile) or {}
    strict = pconf.get("strict_doc_schema", profile == "standard")
    if not strict:
        return []
    g = effective_graph(st, graph)
    node = (g.get("stages") or {}).get(stage) or {}
    arts = node.get("artifacts") or []

    def read(rel):
        p = resolve_path(rel)
        return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""

    problems = []
    if stage == "S1":
        rel = next((a for a in arts if a.endswith("PRD.md")), norm_path("project/prd/PRD.md"))
        txt = read(rel)
        if not txt:
            return []
        if not re.search(r"\bR-\d+\b", txt):
            problems.append("PRD 缺少需求编号 R-xxx: %s" % rel)
        if not re.search(r"\bAC-\d+-\d+\b", txt):
            problems.append("PRD 缺少验收标准编号 AC-xxx-x: %s" % rel)
        if not (re.search(r"\bGiven\b", txt, re.I) and re.search(r"\bWhen\b", txt, re.I) and re.search(r"\bThen\b", txt, re.I)):
            problems.append("PRD 缺少 Given/When/Then 可观察验收描述: %s" % rel)
        if not re.search(r"不做|不包含|明确不做|范围外", txt):
            problems.append("PRD 缺少「明确不做项」: %s" % rel)
    elif stage == "S4":
        rel = next((a for a in arts if "S4-current-iteration" in a), norm_path("project/specs/S4-current-iteration.md"))
        txt = read(rel)
        if not txt:
            return []
        if not (re.search(r"\bR-\d+\b", txt) and re.search(r"\bAC-\d+-\d+\b", txt) and re.search(r"\bT-\d+\b", txt)):
            problems.append("S4 规格缺少 R-xxx / AC-xxx-x / T-xxx 编号: %s" % rel)
        mapped = any(re.search(r"\bR-\d+\b", ln) and re.search(r"\bAC-\d+-\d+\b", ln) and re.search(r"\bT-\d+\b", ln)
                     for ln in txt.splitlines())
        if not mapped:
            problems.append("S4 规格缺少同行 R→AC→T 映射行: %s" % rel)
    elif stage == "S6":
        prd_txt = read(norm_path("project/prd/PRD.md"))
        cov_rel = norm_path("project/tests/ac-coverage.md")
        cov_txt = read(cov_rel)
        expected = set(re.findall(r"\bAC-\d+-\d+\b", prd_txt))
        if expected:
            if not cov_txt:
                problems.append("缺少 AC 覆盖映射文件: %s" % cov_rel)
            else:
                missing = sorted(expected - set(re.findall(r"\bAC-\d+-\d+\b", cov_txt)))
                if missing:
                    problems.append("AC 覆盖未与 PRD 对齐，缺少: %s" % ", ".join(missing[:8]))
    return problems


def stage_exit_problems(stage, st, graph, run_checks=False):
    problems = []
    g = effective_graph(st, graph)
    node = (g.get("stages") or {}).get(stage) or {}
    for art in node.get("artifacts") or []:
        p = resolve_path(art)
        if not p.exists() or p.stat().st_size == 0:
            problems.append("缺产物或产物为空: %s" % art)
    for fz in node.get("freezes") or []:
        problems.extend(freeze_problems(g, st, fz))
    if node.get("needs_doc_sync"):
        pending = st.get("pending_doc_sync") or []
        if pending:
            problems.append("还有待同步文档: %s" % "; ".join(str(x) for x in pending))
    if node.get("needs_review"):
        rv = (st.get("reviews") or {}).get("latest") or {}
        if not rv:
            problems.append("缺独立审核记录（reviews.latest 为空）")
        else:
            if rv.get("stage") != stage:
                problems.append("最新审核记录不是针对 %s 的（当前: %s）" % (stage, rv.get("stage")))
            if rv.get("verdict") not in ("PASS", "PASS_WITH_GAPS"):
                problems.append("审核结论不可通过: %s" % rv.get("verdict"))
            try:
                if int(rv.get("open_blockers") or 0) > 0:
                    problems.append("审核仍有未关闭阻塞项: %s" % rv.get("open_blockers"))
            except Exception:
                problems.append("审核阻塞项数量无效")
            rep = rv.get("report") or ""
            if not rep or not resolve_path(rep).exists():
                problems.append("审核报告文件缺失: %s" % rep)
            try:
                fdata = load_findings()
                for f in fdata.get("findings") or []:
                    if not isinstance(f, dict) or f.get("review") != rv.get("id"):
                        continue
                    if str(f.get("level", "")).upper() in ("P0", "P1") and f.get("status") in ("open", "fixed"):
                        problems.append("审核发现未关闭: %s（%s，status=%s）" % (f.get("id"), f.get("level"), f.get("status")))
            except Exception as exc:
                problems.append("审核发现台账读取失败: %s" % exc)
    problems.extend(_doc_schema_problems(stage, st, graph))
    problems.extend(_evidence_problems(stage, st, graph))
    if run_checks:
        problems.extend(_run_stage_checks(stage, graph))
    return problems


def open_overrides(st, stage=None):
    res = []
    for item in st.get("overrides") or []:
        if item.get("closed_at"):
            continue
        if stage and item.get("stage") != stage:
            continue
        res.append(item)
    return res


def check_entry_missing(stage, st, graph):
    g = effective_graph(st, graph)
    node = (g.get("stages") or {}).get(stage)
    if not node:
        return ["阶段不存在: %s" % stage]
    missing = []
    for req in node.get("requires") or []:
        rst = status_of(st, req)
        if rst not in ("approved", "done"):
            missing.append("前置 %s（%s）未通过，当前状态=%s" % (req, stage_name(g, req), rst))
        else:
            for p in stage_exit_problems(req, st, g):
                missing.append("前置 %s: %s" % (req, p))
    return missing


# --------------------------------------------------------------------------
# CLI 命令
# --------------------------------------------------------------------------
def cmd_status(args):
    st = load_state()
    graph = effective_graph(st, load_graph()) if st else load_graph()
    if not st:
        if "--json" in args:
            print(json.dumps({"stop_reason": "ENTRY_MISSING",
                              "exit_code": STOP_REASONS["ENTRY_MISSING"],
                              "error": "未找到 %s，项目尚未初始化工作流。" % STATE_REL}, ensure_ascii=False, indent=2))
            return STOP_REASONS["ENTRY_MISSING"]
        print("未找到 %s，项目尚未初始化工作流。" % STATE_REL)
        return 1
    cur = st.get("current_stage", "?")
    missing = check_entry_missing(cur, st, graph)
    exit_probs = stage_exit_problems(cur, st, graph)
    reason, code = classify_problems(missing + exit_probs)
    if "--json" in args:
        node = (graph.get("stages") or {}).get(cur) or {}
        payload = {
            "project": st.get("project_name"),
            "profile": st.get("profile"),
            "iteration": st.get("current_iteration", 1),
            "state_dir": STATE_DIR,
            "current_stage": cur,
            "stage_name": stage_name(graph, cur),
            "stage_status": status_of(st, cur),
            "next_action": st.get("next_action") or "",
            "stop_reason": reason,
            "exit_code": code,
            "allowed_stop_reasons": STOP_REASONS,
            "entry_gaps": [{"code": classify_problems([m])[0], "message": m} for m in missing],
            "exit_gaps": [{"code": classify_problems([p])[0], "message": p} for p in exit_probs],
            "checks": [c if isinstance(c, str) else " ".join(str(x) for x in c)
                       for c in (node.get("checks") or [])],
            "freezes": {fname: {"frozen": bool(f.get("frozen")),
                                "problems": freeze_problems(graph, st, fname) if f.get("frozen") else []}
                        for fname, f in (st.get("freezes") or {}).items()},
            "pending_doc_sync": [str(x) for x in (st.get("pending_doc_sync") or [])],
            "open_overrides": [str(x.get("id")) for x in open_overrides(st)],
            "latest_review": (st.get("reviews") or {}).get("latest") or None,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print("项目: %s | 配置: %s | 迭代: %s" % (st.get("project_name"), st.get("profile"), st.get("current_iteration", 1)))
    print("当前阶段: %s %s [%s]" % (cur, stage_name(graph, cur), status_of(st, cur)))
    print("next_action: %s" % (st.get("next_action") or ""))
    print("stop_reason: %s (exit=%d)" % (reason, code))
    print("阶段状态:")
    for sid in (graph.get("stages") or {}):
        print("  %s %-16s %s" % (sid, stage_name(graph, sid), status_of(st, sid)))
    frezes = st.get("freezes") or {}
    if frezes:
        print("冻结:")
        for fname, f in frezes.items():
            mark = "已冻结" if f.get("frozen") else "未冻结"
            probs = freeze_problems(graph, st, fname) if f.get("frozen") else []
            suffix = " (异常: %s)" % "; ".join(probs) if probs else ""
            print("  %s: %s%s" % (fname, mark, suffix))
    pend = st.get("pending_doc_sync") or []
    print("待同步文档: %s" % ("; ".join(str(x) for x in pend) if pend else "无"))
    ovs = open_overrides(st)
    print("未关闭跳过记录: %s" % (", ".join(str(x.get("id")) for x in ovs) if ovs else "无"))
    rv = (st.get("reviews") or {}).get("latest") or {}
    if rv:
        print("最新审核: %s stage=%s verdict=%s open_blockers=%s report=%s evidence=%s"
              % (rv.get("id", ""), rv.get("stage"), rv.get("verdict"), rv.get("open_blockers"),
                 rv.get("report"), len(rv.get("evidence") or [])))
    if missing:
        print("当前阶段前置缺口:")
        for m in missing:
            print("  - %s" % m)
    if exit_probs:
        print("当前阶段完成缺口:")
        for p in exit_probs:
            print("  - %s" % p)
    else:
        print("当前阶段完成条件: 已满足（可 approve）")
    return 0


def cmd_check_entry(args):
    stage = args[0]
    st = load_state()
    graph = effective_graph(st, load_graph())
    missing = check_entry_missing(stage, st, graph)
    if not missing:
        print("OK: 进入 %s（%s）的前置已满足。" % (stage, stage_name(graph, stage)))
        return 0
    print("PAUSE: 进入 %s（%s）的前置未完成：" % (stage, stage_name(graph, stage)))
    for m in missing:
        print("  - %s" % m)
    stop, code = _stop_line(missing)
    print(stop)
    print("请用户选择：1) 补齐前置后再进入；2) 跳过前置（用 override 记录后再进入）。")
    return code


def cmd_enter(args):
    stage = args[0]
    st = load_state()
    graph = effective_graph(st, load_graph())
    missing = check_entry_missing(stage, st, graph)
    if missing:
        ovs = open_overrides(st, stage)
        if not ovs:
            print("PAUSE: 进入 %s（%s）的前置未完成：" % (stage, stage_name(graph, stage)))
            for m in missing:
                print("  - %s" % m)
            stop, code = _stop_line(missing)
            print(stop)
            print("未进入。请用户选择：补齐前置，或先运行 override 记录跳过后再 enter。")
            return code
        print("已有用户确认的跳过记录 %s，带缺口进入 %s。" % (", ".join(str(x.get("id")) for x in ovs), stage))
    st["current_stage"] = stage
    set_status(st, stage, _active_status(stage))
    st["next_action"] = "%s %s：按 %s/workflow.md 阶段清单推进" % (stage, stage_name(graph, stage), STATE_DIR)
    save_state(st)
    log_line("CLI enter %s (open_overrides=%s)" % (stage, len(open_overrides(st, stage))))
    print("已进入 %s（%s），状态 %s。" % (stage, stage_name(graph, stage), _active_status(stage)))
    return 0


def _get_flag(args, name, default=None):
    if name in args:
        idx = args.index(name)
        if idx + 1 < len(args):
            return args[idx + 1]
    return default


def _get_flags(args, name):
    """读取可重复出现的命令行参数，例如 --evidence a --evidence b。"""
    res = []
    i = 0
    while i < len(args):
        if args[i] == name and i + 1 < len(args):
            res.append(args[i + 1])
            i += 2
        else:
            i += 1
    return res


def cmd_approve(args):
    stage = args[0]
    by = _get_flag(args, "--by", "")
    st = load_state()
    graph = effective_graph(st, load_graph())
    if not by:
        print("拒绝: approve 必须带 --by（人工门写 --by user；脚本/机器门写 --by machine）。")
        return 1
    if stage != st.get("current_stage"):
        print("拒绝: 只能批准当前阶段 %s，不能批准 %s。" % (st.get("current_stage"), stage))
        return 1
    probs = stage_exit_problems(stage, st, graph, run_checks=True)
    if probs:
        print("拒绝: %s 完成条件未满足：" % stage)
        for p in probs:
            print("  - %s" % p)
        stop, code = _stop_line(probs)
        print(stop)
        return code
    node = (graph.get("stages") or {}).get(stage) or {}
    if node.get("human_gate") and by != "user":
        print("拒绝: %s 是人工门，必须由用户确认后用 --by user 批准。" % stage)
        print(_stop_line(["人工门必须由用户确认"])[0])
        return STOP_REASONS["HUMAN_GATE_REQUIRED"]
    stages = st.setdefault("stages", {})
    entry = stages.setdefault(stage, {})
    entry["status"] = "approved"
    entry["approved_by"] = by
    entry["approved_at"] = now_iso()
    st["next_action"] = "运行 advance 推进到下一阶段" if stage != "S8" else "运行 advance 进入下一迭代（S4）或收尾"
    save_state(st)
    log_line("CLI approve %s by=%s" % (stage, by))
    print("已批准 %s（%s），状态 approved。" % (stage, stage_name(graph, stage)))
    return 0


def cmd_advance(args):
    st = load_state()
    graph = effective_graph(st, load_graph())
    cur = st.get("current_stage")
    if status_of(st, cur) != "approved":
        print("拒绝推进: 当前阶段 %s 状态=%s，需先 approve。" % (cur, status_of(st, cur)))
        return 1
    probs = stage_exit_problems(cur, st, graph, run_checks=True)
    if probs:
        print("拒绝推进: %s 完成条件已失效：" % cur)
        for p in probs:
            print("  - %s" % p)
        stop, code = _stop_line(probs)
        print(stop)
        return code
    next_map = graph.get("next") or {}
    nxt = next_map.get(cur)
    if not nxt:
        print("拒绝推进: stage_graph 未配置 %s 的 next。" % cur)
        return 1
    set_status(st, cur, "done")
    loop_stages = graph.get("loop_stages") or []
    if cur in loop_stages and nxt == loop_stages[0]:
        st["current_iteration"] = int(st.get("current_iteration") or 1) + 1
        for sid in loop_stages:
            set_status(st, sid, "todo")
        st.setdefault("reviews", {})["latest"] = None
        st["pending_doc_sync"] = []
        for item in st.get("overrides") or []:
            if not item.get("closed_at"):
                item["closed_at"] = now_iso()
    st["current_stage"] = nxt
    set_status(st, nxt, _active_status(nxt))
    st["next_action"] = "%s %s：先读 %s/workflow.md 该阶段清单与 %s/specs/ 对应规格" % (nxt, stage_name(graph, nxt), STATE_DIR, STATE_DIR)
    save_state(st)
    log_line("CLI advance %s -> %s (iter=%s)" % (cur, nxt, st.get("current_iteration")))
    print("已推进: %s done -> 进入 %s（%s），iteration=%s。" % (cur, nxt, stage_name(graph, nxt), st.get("current_iteration")))
    return 0


def cmd_freeze(args):
    fname = args[0]
    st = load_state()
    graph = load_graph()
    paths = freeze_paths(graph, fname)
    if not paths:
        print("拒绝: stage_graph 中未定义冻结项 %s。" % fname)
        return 1
    hashes = {}
    missing = []
    for rel in paths:
        p = resolve_path(rel)
        if not p.exists() or p.stat().st_size == 0:
            missing.append(rel)
        else:
            hashes[rel] = sha256_file(p)
    if missing:
        print("拒绝冻结 %s: 文件缺失或为空: %s" % (fname, ", ".join(missing)))
        return 1
    fstate = st.setdefault("freezes", {}).setdefault(fname, {})
    fstate["frozen"] = True
    fstate["paths"] = paths
    fstate["sha256"] = hashes
    digest = _freeze_checks_digest(graph, fname)
    if digest:
        fstate["checks_sha256"] = digest
    else:
        fstate.pop("checks_sha256", None)
    fstate["frozen_at"] = now_iso()
    save_state(st)
    log_line("CLI freeze %s (checks_bound=%s)" % (fname, bool(digest)))
    print("已冻结 %s: %s%s" % (fname, ", ".join(paths), "（含检查清单哈希）" if digest else ""))
    return 0


def cmd_unfreeze(args):
    fname = args[0]
    reason = _get_flag(args, "--reason", "")
    if not reason:
        print("拒绝: unfreeze 必须带 --reason（变更原因/CR 编号）。")
        return 1
    st = load_state()
    fstate = (st.get("freezes") or {}).get(fname) or {}
    if not fstate.get("frozen"):
        print("%s 当前未冻结。" % fname)
        return 0
    fstate["frozen"] = False
    fstate["unfrozen_at"] = now_iso()
    changes = st.setdefault("changes", [])
    seq = len(changes) + 1
    changes.append({
        "id": "CR-01-%02d" % seq,
        "freeze": fname,
        "reason": reason,
        "at": now_iso(),
    })
    save_state(st)
    log_line("CLI unfreeze %s reason=%s" % (fname, reason))
    print("已解冻 %s，记录变更 CR-01-%02d。下游阶段需重新确认后再推进。" % (fname, seq))
    return 0


def cmd_review_add(args):
    stage = args[0]
    report = _get_flag(args, "--file", "")
    verdict = _get_flag(args, "--verdict", "")
    blockers = _get_flag(args, "--open-blockers", "0")
    evidence_paths = _get_flags(args, "--evidence")
    if not report or not verdict:
        print("用法: review-add <stage> --file reviews/xxx.md --verdict PASS|PASS_WITH_GAPS|FAIL --open-blockers 0 [--evidence path ...]")
        return 1
    if verdict not in ("PASS", "PASS_WITH_GAPS", "FAIL"):
        print("拒绝: verdict 只能是 PASS / PASS_WITH_GAPS / FAIL。")
        return 1
    rp = resolve_path(report)
    if not rp.exists() or rp.stat().st_size == 0:
        print("拒绝: 审核报告不存在或为空: %s" % report)
        return 1
    evidence = []
    for rel in evidence_paths:
        ep = resolve_path(rel)
        if not ep.exists() or ep.stat().st_size == 0:
            print("拒绝: 审核证据不存在或为空: %s" % rel)
            print(_stop_line(["审核证据缺失: %s" % rel])[0])
            return STOP_REASONS["EVIDENCE_INVALID"]
        evidence.append({"path": rel, "sha256": sha256_file(ep)})
    req = ((load_policy().get("required_evidence") or {}).get(stage) or [])
    provided = set(evidence_paths)
    missing_ev = [rel for rel in req if rel not in provided]
    if missing_ev:
        print("拒绝: 缺少必需审核证据: %s" % ", ".join(missing_ev))
        print(_stop_line(["审核缺少必需证据: %s" % ", ".join(missing_ev)])[0])
        return STOP_REASONS["EVIDENCE_INVALID"]
    st = load_state()
    if stage == "S7":
        probs = _bug_recall_gate_problems(st, report)
        if probs:
            print("拒绝: S7 审核硬门未满足：")
            for p in probs:
                print("  - %s" % p)
            return 1
    reviews = st.setdefault("reviews", {})
    rv = reviews.get("latest") or {}
    seq = int(rv.get("round") or 0) + 1 if rv.get("stage") == stage else 1
    reviews["latest"] = {
        "id": "RV-%s-%02d" % (stage, seq),
        "stage": stage,
        "report": report,
        "report_sha256": sha256_file(rp),
        "evidence_bound": True,
        "verdict": verdict,
        "open_blockers": int(blockers),
        "evidence": evidence,
        "round": seq,
        "recorded_at": now_iso(),
    }
    save_state(st)
    log_line("CLI review-add %s verdict=%s blockers=%s report=%s evidence=%s"
             % (stage, verdict, blockers, report, len(evidence)))
    print("已记录审核 %s: stage=%s verdict=%s open_blockers=%s report=%s report_sha256=%s evidence=%s 项"
          % (reviews["latest"]["id"], stage, verdict, blockers, report,
             reviews["latest"]["report_sha256"][:12], len(evidence)))
    return 0


def cmd_override(args):
    stage = args[0]
    missing = _get_flag(args, "--missing", "")
    reason = _get_flag(args, "--reason", "")
    if not missing or not reason:
        print("用法: override <stage> --missing \"缺什么\" --reason \"为什么跳过\"")
        return 1
    st = load_state()
    overrides = st.setdefault("overrides", [])
    seq = len(overrides) + 1
    item = {
        "id": "OV-%02d" % seq,
        "stage": stage,
        "missing": missing,
        "reason": reason,
        "created_at": now_iso(),
    }
    overrides.append(item)
    save_state(st)
    log_line("CLI override %s %s" % (item["id"], stage))
    print("已记录跳过 %s（阶段 %s），后续进入该阶段会放行但留痕。" % (item["id"], stage))
    return 0


def cmd_pending(args):
    sub = args[0] if args else "list"
    st = load_state()
    pend = list(st.get("pending_doc_sync") or [])
    if sub == "add":
        desc = " ".join(args[1:]).strip()
        if not desc:
            print("用法: pending-add \"待同步的文档/内容\"")
            return 1
        pend.append(desc)
        st["pending_doc_sync"] = pend
        save_state(st)
        print("已登记待同步文档: %s" % desc)
        return 0
    if sub == "clear":
        idx_s = args[1] if len(args) > 1 else "all"
        if idx_s == "all":
            st["pending_doc_sync"] = []
            save_state(st)
            print("已清空待同步文档。")
            return 0
        try:
            idx = int(idx_s) - 1
            val = pend.pop(idx)
        except Exception:
            print("用法: pending-clear <序号|all>（序号从 1 开始）")
            return 1
        st["pending_doc_sync"] = pend
        save_state(st)
        print("已清除待同步文档: %s" % val)
        return 0
    print("待同步文档: %s" % ("; ".join(str(x) for x in pend) if pend else "无"))
    return 0


def cmd_reset_project(args):
    name = _get_flag(args, "--name", "")
    reason = _get_flag(args, "--reason", "")
    if not name or not reason:
        print("用法: reset-project --name \"项目名\" --reason \"为什么重置\"")
        return 1
    st = load_state()
    if not st:
        print("未找到 project/project_state.yaml，无法重置。")
        return 1
    graph = load_graph()
    graph["project_name"] = name
    write_yaml(GRAPH_PATH, graph)
    stages = {}
    for sid in graph.get("stages") or {}:
        if sid == "S0":
            stages[sid] = {"status": "done", "approved_by": "machine"}
        elif sid == "S1":
            stages[sid] = {"status": "doing"}
        else:
            stages[sid] = {"status": "todo"}
    freezes = {}
    for fname, fnode in (graph.get("freezes") or {}).items():
        freezes[fname] = {"frozen": False, "paths": list((fnode or {}).get("paths") or [])}
    fresh = {
        "kit_version": st.get("kit_version", 1),
        "project_name": name,
        "profile": st.get("profile") or graph.get("profile") or "standard",
        "current_stage": "S1",
        "current_iteration": 1,
        "next_action": "S1 需求与验收标准：补充 %s/inputs/ 新项目原始需求，再按 %s/workflow.md 起草 %s/prd/PRD.md（含 R-xxx 与 AC-xxx-x、明确不做项）" % (STATE_DIR, STATE_DIR, STATE_DIR),
        "stages": stages,
        "freezes": freezes,
        "reviews": {"latest": None},
        "pending_doc_sync": [],
        "overrides": [],
        "blockers": [],
        "changes": [],
    }
    save_state(fresh)
    log_line("CLI reset-project name=%s reason=%s" % (name, reason))
    print("已重置项目: project_name=%s，回到 S1（需求与验收标准）；冻结/审核/跳过/待同步记录已清空。" % name)
    return 0


def cmd_rename_project(args):
    name = _get_flag(args, "--name", "")
    if not name:
        print("用法: rename-project --name \"新项目名\"")
        return 1
    st = load_state()
    if not st:
        print("未找到 project/project_state.yaml。")
        return 1
    graph = load_graph()
    old = st.get("project_name") or graph.get("project_name") or ""
    st["project_name"] = name
    graph["project_name"] = name
    write_yaml(GRAPH_PATH, graph)
    save_state(st)
    log_line("CLI rename-project %s -> %s" % (old, name))
    print("已更新项目名称: %s -> %s" % (old, name))
    return 0


# --------------------------------------------------------------------------
# 缺陷模式库 / 审核发现台账 / 状态迁移扩展
# --------------------------------------------------------------------------
def _split_csv(value):
    if not value:
        return []
    if isinstance(value, list):
        raw = value
    else:
        raw = str(value).split(",")
    out = []
    for item in raw:
        s = str(item).strip()
        if s and s not in out:
            out.append(s)
    return out


def _parse_version_from_file(path):
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return ""
    if not lines or lines[0].strip() != "---":
        return ""
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        m = re.match(r"^version:\s*(.+?)\s*$", ln)
        if m:
            return m.group(1).strip().strip('"').strip("'")
    return ""


def _build_artifacts(st, graph):
    arts = {}
    for fname, fstate in (st.get("freezes") or {}).items():
        if not isinstance(fstate, dict):
            continue
        paths = fstate.get("paths") or freeze_paths(graph, fname)
        versions = []
        for rel in paths:
            v = _parse_version_from_file(resolve_path(rel))
            if v and v not in versions:
                versions.append(v)
        art = {
            "paths": list(paths),
            "version": ", ".join(versions),
            "status": "frozen" if fstate.get("frozen") else "draft",
        }
        if isinstance(fstate.get("sha256"), dict) and fstate["sha256"]:
            art["sha256"] = dict(fstate["sha256"])
        arts[fname] = art
    return arts


def cmd_block(args):
    if not args:
        print("用法: block <stage> --reason \"阻塞原因\"")
        return 1
    stage = args[0]
    reason = _get_flag(args, "--reason", "")
    if not reason:
        print("拒绝: block 必须带 --reason。")
        return 1
    st = load_state()
    if not st:
        print("未找到 project/project_state.yaml。")
        return 1
    if stage != st.get("current_stage"):
        print("拒绝: 只能阻塞当前阶段 %s，不能阻塞 %s。" % (st.get("current_stage"), stage))
        return 1
    node = (st.get("stages") or {}).get(stage)
    if not isinstance(node, dict):
        node = {}
        st.setdefault("stages", {})[stage] = node
    if node.get("status") == "done":
        print("拒绝: %s 已完成，不能标记 blocked。" % stage)
        return 1
    set_status(st, stage, "blocked")
    node["blocked_reason"] = reason
    node["blocked_at"] = now_iso()
    st["next_action"] = "%s 被阻塞：%s（解决后 unblock %s）" % (stage, reason, stage)
    save_state(st)
    log_line("CLI block %s reason=%s" % (stage, reason))
    print("已阻塞 %s：%s" % (stage, reason))
    return 0


def cmd_unblock(args):
    if not args:
        print("用法: unblock <stage>")
        return 1
    stage = args[0]
    st = load_state()
    if not st:
        print("未找到 project/project_state.yaml。")
        return 1
    node = (st.get("stages") or {}).get(stage) or {}
    if node.get("status") != "blocked":
        print("%s 当前状态=%s，不是 blocked。" % (stage, node.get("status", "todo")))
        return 1
    new_status = _active_status(stage)
    set_status(st, stage, new_status)
    node.pop("blocked_reason", None)
    node.pop("blocked_at", None)
    save_state(st)
    log_line("CLI unblock %s -> %s" % (stage, new_status))
    print("已解除阻塞 %s，状态恢复 %s。" % (stage, new_status))
    return 0


def cmd_ensure_fields(args):
    st = load_state()
    if not st:
        print("未找到 project/project_state.yaml。")
        return 1
    graph = load_graph()
    added = []
    if st.get("schema_version") != 2:
        st["schema_version"] = 2
        added.append("schema_version")
    if "artifacts" not in st:
        st["artifacts"] = _build_artifacts(st, graph)
        added.append("artifacts")
    if "assumptions" not in st:
        st["assumptions"] = []
        added.append("assumptions")
    if "open_questions" not in st:
        st["open_questions"] = []
        added.append("open_questions")
    gates = st.get("gates")
    if not isinstance(gates, dict):
        st["gates"] = {}
        added.append("gates")
    bugs = st.get("bugs")
    if not isinstance(bugs, dict):
        bugs = {}
        st["bugs"] = bugs
        added.append("bugs")
    if "index" not in bugs:
        bugs["index"] = BUGS_INDEX_REL
    if "last_recalled" not in bugs:
        bugs["last_recalled"] = {}
    unknown = []
    for sid, node in (st.get("stages") or {}).items():
        if isinstance(node, dict) and node.get("status") not in VALID_STAGE_STATUSES:
            unknown.append("%s=%s" % (sid, node.get("status")))
    save_state(st)
    log_line("CLI ensure-fields added=%s" % ",".join(added))
    print("状态字段已补齐: %s" % (", ".join(added) if added else "无新增（已是最新）"))
    if unknown:
        print("警告: 存在未定义阶段状态: %s" % ", ".join(unknown))
    return 0


def cmd_policy_add(args):
    if len(args) < 2:
        print("用法: policy-add <code_roots|frontend_roots|confirm_sensitive_globs> <值>")
        return 1
    name, value = args[0], args[1]
    policy = load_policy()
    lst = policy.get(name)
    if lst is None:
        lst = []
    if not isinstance(lst, list):
        print("拒绝: gate_policy.%s 不是列表。" % name)
        return 1
    if value in lst:
        print("已存在: %s -> %s（无需修改）" % (name, value))
        return 0
    lst.append(value)
    policy[name] = lst
    write_yaml(POLICY_PATH, policy)
    log_line("CLI policy-add %s %s" % (name, value))
    print("已追加 gate_policy.%s: %s" % (name, value))
    return 0


# ---- 审核发现台账 ----
def load_findings():
    path = ROOT / FINDINGS_REL
    data = read_yaml(path) if path.exists() else {}
    if not isinstance(data, dict):
        data = {}
    if "version" not in data:
        data["version"] = 1
    if not isinstance(data.get("findings"), list):
        data["findings"] = []
    return data


def save_findings(data):
    write_yaml(ROOT / FINDINGS_REL, data)


def cmd_finding_add(args):
    if not args:
        print("用法: finding-add <review-id> --level P0|P1|P2 --title \"...\" [--evidence \"...\"]")
        return 1
    review = args[0]
    level = _get_flag(args, "--level", "").upper()
    title = _get_flag(args, "--title", "")
    evidence = _get_flag(args, "--evidence", "")
    if level not in ("P0", "P1", "P2") or not title:
        print("拒绝: 需要 --level P0|P1|P2 与 --title。")
        return 1
    data = load_findings()
    findings = data["findings"]
    prefix = "%s-%s-" % (review, level)
    seq = 0
    for f in findings:
        if isinstance(f, dict) and str(f.get("id", "")).startswith(prefix):
            try:
                seq = max(seq, int(str(f.get("id")).rsplit("-", 1)[1]))
            except Exception:
                pass
    fid = "%s%02d" % (prefix, seq + 1)
    parts = review.split("-")
    stage = parts[1] if len(parts) >= 2 and parts[0] == "RV" else ""
    item = {
        "id": fid,
        "review": review,
        "stage": stage,
        "level": level,
        "title": title,
        "status": "open",
        "evidence": evidence,
        "history": [],
    }
    findings.append(item)
    save_findings(data)
    log_line("CLI finding-add %s level=%s" % (fid, level))
    print("已登记审核发现 %s（%s, status=open）" % (fid, level))
    return 0


def cmd_finding_set(args):
    if not args:
        print("用法: finding-set <finding-id> --status open|fixed|verified|accepted_risk|rejected [--evidence \"...\"] [--by user]")
        return 1
    fid = args[0]
    status = _get_flag(args, "--status", "")
    evidence = _get_flag(args, "--evidence", "")
    by = _get_flag(args, "--by", "")
    if status not in VALID_FINDING_STATUSES:
        print("拒绝: status 只能是 %s。" % " / ".join(VALID_FINDING_STATUSES))
        return 1
    if status in ("fixed", "verified", "accepted_risk", "rejected") and not evidence:
        print("拒绝: 置为 %s 必须带 --evidence（修复 diff/复审证据/理由）。" % status)
        return 1
    if status == "accepted_risk" and by != "user":
        print("拒绝: accepted_risk 必须由用户确认后带 --by user。")
        return 1
    data = load_findings()
    target = None
    for f in data["findings"]:
        if isinstance(f, dict) and f.get("id") == fid:
            target = f
            break
    if target is None:
        print("未找到审核发现: %s" % fid)
        return 1
    target["status"] = status
    if evidence:
        target["evidence"] = evidence
    hist = target.get("history")
    if not isinstance(hist, list):
        hist = []
        target["history"] = hist
    hist.append({"at": now_iso(), "status": status, "evidence": evidence, "by": by})
    save_findings(data)
    log_line("CLI finding-set %s status=%s by=%s" % (fid, status, by))
    print("已更新审核发现 %s -> %s" % (fid, status))
    return 0


# ---- 缺陷模式库 ----
def load_bug_index():
    path = ROOT / BUGS_INDEX_REL
    data = read_yaml(path) if path.exists() else {}
    if not isinstance(data, dict):
        data = {}
    if "version" not in data:
        data["version"] = 1
    if not isinstance(data.get("entries"), list):
        data["entries"] = []
    return data


def save_bug_index(data):
    write_yaml(ROOT / BUGS_INDEX_REL, data)


def _split_frontmatter(text):
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            fm = yaml_load("".join(lines[1:i])) or {}
            body = "".join(lines[i + 1:]).lstrip("\n")
            return fm, body
    return {}, text


def _join_frontmatter(fm, body):
    return "---\n" + yaml_dump(fm) + "---\n\n" + body


def _next_id(directory, prefix, width):
    max_n = 0
    if directory.exists():
        for p in directory.glob(prefix + "*.md"):
            m = re.search(r"(\d+)$", p.stem)
            if m:
                max_n = max(max_n, int(m.group(1)))
    return "%s%0*d" % (prefix, width, max_n + 1)


def cmd_bug_add(args):
    title = _get_flag(args, "--title", "")
    if not title:
        print("用法: bug-add --title \"...\" --defect-type \"...\" --module \"m1,m2\" --path \"p1,p2\" --keywords \"k1,k2\" --symptoms \"s1,s2\" [--root-cause ...] [--fix-pattern ...] [--evidence ...] [--boundary ...] [--tests \"t1,t2\"] [--when ...]")
        return 1
    cand_dir = ROOT / BUGS_DIR_REL / "candidates"
    cand_dir.mkdir(parents=True, exist_ok=True)
    cid = _next_id(cand_dir, "BUG-CAND-", 2)
    now = now_iso()
    fm = {
        "id": cid,
        "title": title,
        "status": "candidate",
        "version": 1,
        "created_at": now,
        "updated_at": now,
        "defect_type": _get_flag(args, "--defect-type", "未分类"),
        "modules": _split_csv(_get_flag(args, "--module", "")),
        "applies_when": {
            "keywords": _split_csv(_get_flag(args, "--keywords", "")),
            "paths": _split_csv(_get_flag(args, "--path", "") or _get_flag(args, "--paths", "")),
            "symptoms": _split_csv(_get_flag(args, "--symptoms", "")),
        },
        "superseded_by": "",
    }
    body = "\n".join([
        "# 缺陷模式 — %s %s" % (cid, title),
        "",
        "## 缺陷模式",
        "",
        "待补充",
        "",
        "## 触发条件（applies_when）",
        "",
        _get_flag(args, "--when", "") or "待补充",
        "",
        "## 根本原因",
        "",
        _get_flag(args, "--root-cause", "") or "待补充",
        "",
        "## 修复模式 / 防范措施",
        "",
        _get_flag(args, "--fix-pattern", "") or "待补充",
        "",
        "## 证据与不适用边界",
        "",
        "- 证据：" + (_get_flag(args, "--evidence", "") or "待补充"),
        "- 不适用：" + (_get_flag(args, "--boundary", "") or "待补充"),
        "",
        "## 关联测试 / 回归用例",
        "",
    ])
    tests = _split_csv(_get_flag(args, "--tests", "") or _get_flag(args, "--test", ""))
    if tests:
        body += "\n".join("- `%s`" % t for t in tests) + "\n"
    else:
        body += "- 待补充\n"
    body += "\n## 版本记录\n\n| 版本 | 日期 | 变更 |\n| --- | --- | --- |\n| 1 | %s | 候选生成 |\n" % now[:10]
    (cand_dir / (cid + ".md")).write_text(_join_frontmatter(fm, body), encoding="utf-8")
    log_line("CLI bug-add %s" % cid)
    print("已生成缺陷模式候选: docs/bugs/candidates/%s.md（人工确认后用 bug-approve %s --by user 入库）" % (cid, cid))
    return 0


def cmd_bug_approve(args):
    if not args:
        print("用法: bug-approve <BUG-CAND-xx> --by user")
        return 1
    cid = args[0]
    by = _get_flag(args, "--by", "")
    if by != "user":
        print("拒绝: 入库必须人工批准，带 --by user。")
        return 1
    cand_path = ROOT / BUGS_DIR_REL / "candidates" / (cid + ".md")
    if not cand_path.exists():
        print("未找到候选记录: docs/bugs/candidates/%s.md" % cid)
        return 1
    fm, body = _split_frontmatter(cand_path.read_text(encoding="utf-8"))
    entries_dir = ROOT / BUGS_DIR_REL / "entries"
    entries_dir.mkdir(parents=True, exist_ok=True)
    new_id = _next_id(entries_dir, "BUG-", 3)
    now = now_iso()
    fm["candidate_id"] = cid
    fm["id"] = new_id
    fm["status"] = "active"
    fm["approved_by"] = "user"
    fm["approved_at"] = now
    fm["updated_at"] = now
    fm.setdefault("version", 1)
    if not fm.get("superseded_by"):
        fm["superseded_by"] = ""
    body = re.sub(r"# 缺陷模式 — %s" % re.escape(cid), "# 缺陷模式 — %s" % new_id, body, count=1)
    (entries_dir / (new_id + ".md")).write_text(_join_frontmatter(fm, body), encoding="utf-8")
    cand_path.unlink()
    applies = fm.get("applies_when") if isinstance(fm.get("applies_when"), dict) else {}
    data = load_bug_index()
    data["entries"].append({
        "id": new_id,
        "title": fm.get("title", ""),
        "status": "active",
        "defect_type": fm.get("defect_type", ""),
        "modules": fm.get("modules") or [],
        "keywords": applies.get("keywords") or [],
        "paths": applies.get("paths") or [],
        "symptoms": applies.get("symptoms") or [],
        "file": "%s/entries/%s.md" % (BUGS_DIR_REL, new_id),
    })
    save_bug_index(data)
    log_line("CLI bug-approve %s -> %s" % (cid, new_id))
    print("已批准入库: %s -> docs/bugs/entries/%s.md（索引已更新）" % (cid, new_id))
    return 0


def cmd_bug_supersede(args):
    if not args:
        print("用法: bug-supersede <BUG-xxx> --reason \"...\" [--by-bug BUG-yyy]")
        return 1
    bid = args[0]
    reason = _get_flag(args, "--reason", "")
    by_bug = _get_flag(args, "--by-bug", "")
    if not reason:
        print("拒绝: bug-supersede 必须带 --reason。")
        return 1
    path = ROOT / BUGS_DIR_REL / "entries" / (bid + ".md")
    if not path.exists():
        print("未找到正式记录: docs/bugs/entries/%s.md" % bid)
        return 1
    fm, body = _split_frontmatter(path.read_text(encoding="utf-8"))
    now = now_iso()
    fm["status"] = "superseded"
    fm["superseded_by"] = by_bug
    fm["superseded_at"] = now
    fm["superseded_reason"] = reason
    fm["updated_at"] = now
    try:
        fm["version"] = int(fm.get("version") or 1) + 1
    except Exception:
        fm["version"] = 1
    body = body.rstrip() + "\n\n## 状态变更\n\n- %s：标记为 superseded（by %s）；原因：%s。旧记录保留不删除。\n" % (now, by_bug or "-", reason)
    path.write_text(_join_frontmatter(fm, body), encoding="utf-8")
    data = load_bug_index()
    for e in data["entries"]:
        if isinstance(e, dict) and e.get("id") == bid:
            e["status"] = "superseded"
            if by_bug:
                e["superseded_by"] = by_bug
    save_bug_index(data)
    log_line("CLI bug-supersede %s by=%s" % (bid, by_bug))
    print("已标记 %s 为 superseded（旧记录保留）。" % bid)
    return 0


def _bug_score(entry, paths, modules, keywords):
    score = 0
    epaths = _split_csv(entry.get("paths")) + _split_csv(entry.get("modules"))
    for p in paths:
        pn = str(p).replace("\\", "/").strip()
        for ep in epaths:
            en = str(ep).replace("\\", "/")
            if pn == en or pn.startswith(en.rstrip("/") + "/") or en.startswith(pn.rstrip("/") + "/"):
                score += 3
                break
    for m in modules:
        mn = str(m).replace("\\", "/")
        for ep in epaths:
            en = str(ep).replace("\\", "/")
            if mn == en or mn in en or en in mn:
                score += 2
                break
    hay = " ".join(_split_csv(entry.get("keywords")) + _split_csv(entry.get("symptoms")) + _split_csv(entry.get("modules")) + [str(entry.get("title", "")), str(entry.get("defect_type", ""))]).lower()
    for kw in keywords:
        if str(kw).lower() in hay:
            score += 1
    return score


def cmd_bug_recall(args):
    paths = _split_csv(_get_flag(args, "--paths", "") or _get_flag(args, "--path", ""))
    modules = _split_csv(_get_flag(args, "--module", "") or _get_flag(args, "--modules", ""))
    keywords = _split_csv(_get_flag(args, "--keywords", "") or _get_flag(args, "--keyword", ""))
    fmt = _get_flag(args, "--format", "md")
    try:
        top = int(_get_flag(args, "--top", "5"))
    except Exception:
        top = 5
    if not paths and not modules and not keywords:
        print("用法: bug-recall --paths \"src/a.py,src/b.py\" --module \"api\" --keywords \"dedupe\" [--top 5] [--format md|json]")
        return 1
    data = load_bug_index()
    scored = []
    for e in data["entries"]:
        if not isinstance(e, dict) or e.get("status") != "active":
            continue
        sc = _bug_score(e, paths, modules, keywords)
        if sc > 0:
            scored.append((sc, e))
    scored.sort(key=lambda x: (-x[0], str(x[1].get("id", ""))))
    picked = [e for _, e in scored[:top]]
    ids = [str(e.get("id")) for e in picked]
    query_bits = []
    if paths:
        query_bits.append("paths=" + ",".join(paths))
    if modules:
        query_bits.append("module=" + ",".join(modules))
    if keywords:
        query_bits.append("keywords=" + ",".join(keywords))
    query = "; ".join(query_bits)
    recalled_at = now_iso()
    st = load_state()
    if st:
        bugs = st.get("bugs")
        if not isinstance(bugs, dict):
            bugs = {}
            st["bugs"] = bugs
        if "index" not in bugs:
            bugs["index"] = BUGS_INDEX_REL
        bugs["last_recalled"] = {"at": recalled_at, "query": query, "ids": ids, "top": top}
        save_state(st)
    log_line("CLI bug-recall query=%s hits=%s" % (query, ",".join(ids)))
    if fmt == "json":
        print(json.dumps({"query": query, "ids": ids, "entries": picked}, ensure_ascii=False, indent=2))
        return 0
    lines = [
        "## 复用缺陷模式核查",
        "",
        "- 召回时间: %s" % recalled_at,
        "- 查询: %s" % query,
        "",
    ]
    if not picked:
        lines.append("- 无命中记录（缺陷库中无匹配的 active 记录）")
        lines.append("")
        lines.append("| ID | 标题 | 触发条件 | 关联测试 | 审核结论 |")
        lines.append("| --- | --- | --- | --- | --- |")
        lines.append("| 无 | 无命中 | - | - | 已确认无匹配记录 |")
    else:
        lines.append("- 命中记录（必查；在「审核结论」列逐条填写：已核查结果 或 不适用+理由）:")
        lines.append("")
        lines.append("| ID | 标题 | 触发条件 | 关联测试 | 审核结论 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for e in picked:
            when = []
            if e.get("keywords"):
                when.append("keywords: " + ", ".join(_split_csv(e.get("keywords"))))
            if e.get("paths"):
                when.append("paths: " + ", ".join(_split_csv(e.get("paths"))))
            if e.get("symptoms"):
                when.append("symptoms: " + ", ".join(_split_csv(e.get("symptoms"))))
            entry_file = resolve_path(e.get("file", ""))
            tests = []
            if entry_file.exists():
                for ln in entry_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    m = re.match(r"^\s*-\s*`([^`]+)`\s*$", ln)
                    if m:
                        tests.append(m.group(1))
            lines.append("| %s | %s | %s | %s | 待填写 |" % (
                e.get("id", ""), e.get("title", ""),
                "<br>".join(when) if when else "-",
                ", ".join(tests[:3]) if tests else "见记录",
            ))
    print("\n".join(lines))
    return 0


def _bug_recall_gate_problems(st, report):
    probs = []
    marker = "复用缺陷模式核查"
    try:
        text = resolve_path(report).read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return ["审核报告读取失败: %s" % exc]
    if marker not in text:
        probs.append("审核报告缺少固定章节「%s」" % marker)
        section = ""
    else:
        idx = text.find(marker)
        rest = text[idx:]
        m = re.search(r"\n##\s", rest)
        section = rest[: m.start()] if m else rest
    lr = ((st.get("bugs") or {}).get("last_recalled") or {})
    if not lr.get("at"):
        probs.append("未执行缺陷模式召回：请先运行 python scripts/workflow_gate.py bug-recall --paths ... --module ... --keywords ...")
        return probs
    for bid in lr.get("ids") or []:
        if str(bid) not in section:
            probs.append("召回记录 %s 未在「%s」章节给出结论" % (bid, marker))
    return probs


def cmd_manifest(args):
    skip_dirs = {"node_modules", ".venv", "__pycache__", ".pytest_cache", ".git", ".preview-tools", ".qoder", "data", "dist"}
    out_path = _get_flag(args, "--out", "")
    lines = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
        for fn in sorted(filenames):
            # 本地密钥文件不进入审核哈希清单，避免泄露密钥指纹
            if fn == ".env" or fn.startswith(".env."):
                continue
            p = Path(dirpath) / fn
            rel = os.path.relpath(str(p), str(ROOT)).replace("\\", "/")
            try:
                lines.append("%s  %s" % (sha256_file(p)[:16], rel))
            except Exception:
                pass
    lines.sort(key=lambda s: s.split("  ", 1)[-1])
    if out_path:
        resolve_path(out_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("已写入工作区哈希清单: %s（%d 个文件）" % (out_path, len(lines)))
    else:
        sys.stdout.write("\n".join(lines) + "\n")
    return 0


# --------------------------------------------------------------------------
# Hook 入口
# --------------------------------------------------------------------------
def _short_context(st, graph, event):
    cur = st.get("current_stage") or "?"
    parts = ["[workflow] stage=%s %s status=%s iter=%s" % (
        cur, stage_name(graph, cur), status_of(st, cur), st.get("current_iteration", 1))]
    if st.get("next_action"):
        parts.append("next=%s" % st.get("next_action"))
    pend = st.get("pending_doc_sync") or []
    if pend:
        parts.append("pending_doc_sync=[%s]" % "; ".join(str(x) for x in pend))
    ovs = open_overrides(st)
    if ovs:
        parts.append("open_overrides=[%s]" % ",".join(str(x.get("id")) for x in ovs))
    if event == "SessionStart":
        missing = check_entry_missing(cur, st, graph)
        if missing:
            parts.append("当前阶段前置缺口=[%s]" % "; ".join(missing))
        rv = (st.get("reviews") or {}).get("latest") or {}
        if rv:
            parts.append("latest_review=%s verdict=%s blockers=%s" % (rv.get("id"), rv.get("verdict"), rv.get("open_blockers")))
        if cur == "S7":
            parts.append("S7 硬门：审核前先执行 bug-recall，报告须含「复用缺陷模式核查」章节并逐条给结论；审核发现用 finding-add/finding-set 登记。")
        parts.append("必读: %s/workflow.md 与 %s；回答“接下来做什么/进度”前必须先核对阶段清单与缺口；推进或改受保护文件只能用 scripts/workflow_gate.py；文档未同步不算完成。" % (STATE_DIR, STATE_REL))
    else:
        parts.append("回答“接下来做什么/进度”/改源码前，先核对 %s/workflow.md 阶段清单与缺口；受保护文件门禁会拦截并要求用户选择补齐或跳过。" % STATE_DIR)
    return "\n".join(parts)


def _emit_hook_context(event, text):
    out = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}
    print(json.dumps(out, ensure_ascii=False))


def _pre_decision(decision, reason):
    out = {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": reason,
    }}
    print(json.dumps(out, ensure_ascii=False))


def _match_any(rel, patterns):
    for pat in patterns or []:
        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, pat.replace("**", "*")):
            return True
    return False


def _under_any(rel, prefixes):
    for pre in prefixes or []:
        p = str(pre).rstrip("/")
        if rel == p or rel.startswith(p + "/"):
            return True
    return False


def _rel_from_hook(data, raw_path):
    cwd = data.get("cwd") or os.getcwd()
    p = Path(raw_path)
    if not p.is_absolute():
        p = Path(cwd) / p
    try:
        full = p.resolve()
    except Exception:
        full = p
    try:
        full.relative_to(ROOT)
    except Exception:
        return None
    rel = os.path.relpath(str(full), str(ROOT)).replace("\\", "/")
    if rel.startswith("../"):
        return None
    return rel


def hook_session_start():
    st = load_state()
    if not st:
        return 0
    graph = effective_graph(st, load_graph())
    _emit_hook_context("SessionStart", _short_context(st, graph, "SessionStart"))
    log_line("hook SessionStart stage=%s" % st.get("current_stage"))
    return 0


def hook_user_prompt():
    st = load_state()
    if not st:
        return 0
    graph = effective_graph(st, load_graph())
    _emit_hook_context("UserPromptSubmit", _short_context(st, graph, "UserPromptSubmit"))
    log_line("hook UserPromptSubmit stage=%s" % st.get("current_stage"))
    return 0


def _is_review_agent(data):
    for key in ("agent_type", "subagent_type", "agent_name", "agent"):
        v = data.get(key)
        if isinstance(v, str):
            low = v.lower()
            if "审核" in v or "核验" in v or "review" in low:
                return True
    return False


def hook_pre_write(data):
    st = load_state()
    if not st:
        return 0
    graph = effective_graph(st, load_graph())
    policy = load_policy()
    tool_input = data.get("tool_input") or {}
    raw = tool_input.get("file_path") or tool_input.get("path") or ""
    if not raw:
        return 0
    rel = _rel_from_hook(data, raw)
    if not rel:
        return 0
    tool_name = data.get("tool_name") or "Write"

    if rel in PROTECTED:
        reason = ("%s 是工作流状态/规则/台账文件，禁止直接编辑；请使用 scripts/workflow_gate.py 对应命令"
                  "（freeze/unfreeze/approve/advance/review-add/finding-set/bug-approve/override/pending-add）。" % rel)
        _pre_decision("deny", reason)
        log_line("hook %s DENY protected %s" % (tool_name, rel))
        return 0

    if _is_review_agent(data):
        if rel.startswith("reviews/"):
            log_line("hook %s ALLOW review-agent report %s" % (tool_name, rel))
            return 0
        reason = ("审核子代理只读：仅允许写入 reviews/ 下的审核报告；禁止修改 %s（源码/契约/配置/数据/状态文件）。"
                  "如需修改请回到开发窗口。" % rel)
        _pre_decision("deny", reason)
        log_line("hook %s DENY review-agent %s" % (tool_name, rel))
        return 0

    for fname, fstate in (st.get("freezes") or {}).items():
        if not isinstance(fstate, dict) or not fstate.get("frozen"):
            continue
        paths = fstate.get("paths") or freeze_paths(graph, fname)
        if rel in paths:
            reason = ("%s 属于已冻结项 %s，不能直接修改；如确需变更，先向用户确认后执行 "
                      "python scripts/workflow_gate.py unfreeze %s --reason \"变更原因\"，"
                      "并记录变更说明后再改。" % (rel, fname, fname))
            _pre_decision("deny", reason)
            log_line("hook %s DENY frozen %s (%s)" % (tool_name, rel, fname))
            return 0

    code_roots = policy.get("code_roots") or []
    if _under_any(rel, code_roots):
        cur = st.get("current_stage")
        missing = check_entry_missing("S5", st, graph)
        if cur != "S5":
            missing = ["当前阶段为 %s（%s），不是 S5 编码阶段" % (cur, stage_name(graph, cur))] + missing
        if missing and not open_overrides(st, "S5"):
            detail = "\n".join("- %s" % m for m in missing)
            reason = ("写源码 %s 需要处于 S5 编码阶段且前置完成。当前缺口：\n%s\n"
                      "允许本次操作 = 跳过前置继续写入（请随后让 AI 执行 "
                      "python scripts/workflow_gate.py override S5 --missing \"...\" --reason \"用户确认跳过\" 留痕）；\n"
                      "拒绝 = 先补齐前置再进入 S5。" % (rel, detail))
            _pre_decision("ask", reason)
            log_line("hook %s ASK code-gate %s cur=%s missing=%s" % (tool_name, rel, cur, len(missing)))
            return 0
        if _match_any(rel, policy.get("confirm_sensitive_globs") or []):
            reason = ("%s 命中敏感路径规则（隐私/记忆写入/评分规则等），此类变更必须得到用户明确确认后才能继续。"
                      % rel)
            _pre_decision("ask", reason)
            log_line("hook %s ASK sensitive %s" % (tool_name, rel))
            return 0
        if open_overrides(st, "S5") and missing:
            log_line("hook %s ALLOW override %s" % (tool_name, rel))
        return 0

    if _match_any(rel, policy.get("confirm_sensitive_globs") or []):
        reason = "%s 命中敏感路径规则，此类变更必须得到用户明确确认后才能继续。" % rel
        _pre_decision("ask", reason)
        log_line("hook %s ASK sensitive %s" % (tool_name, rel))
        return 0
    return 0


def hook_main(mode):
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}
    try:
        if mode == "session-start":
            return hook_session_start()
        if mode == "user-prompt":
            return hook_user_prompt()
        if mode == "pre-write":
            return hook_pre_write(data)
    except Exception as exc:
        log_line("hook %s ERROR %s" % (mode, exc))
        return 0
    print("未知 hook 模式: %s" % mode, file=sys.stderr)
    return 1


def _version_tuple(v):
    s = str(v or "").strip().lstrip("vV")
    parts = []
    for p in re.split(r"[.\-]", s):
        m = re.match(r"^(\d+)", p)
        if m:
            parts.append(int(m.group(1)))
    return tuple(parts) or (0,)


def cmd_check_update(args):
    """主动查询远端最新 tag，与本地 kit_version 对比；离线时只提示不阻断。"""
    import urllib.request
    repo = _get_flag(args, "--repo", os.environ.get("VIBE_WORKFLOW_REPO", KIT_REPO)).strip("/")
    try:
        timeout = float(_get_flag(args, "--timeout", "5"))
    except Exception:
        timeout = 5.0
    st = load_state()
    current = str(st.get("kit_version") or KIT_VERSION)
    url = "https://api.github.com/repos/%s/tags" % repo
    try:
        req = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "vibe-workflow-kit",
        })
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        tags = [str(x.get("name", "")) for x in data if isinstance(x, dict) and x.get("name")]
    except Exception as exc:
        print("无法查询远端版本（离线或网络受限）: %s" % exc)
        print("本地 kit_version=%s；可手动查看 https://github.com/%s/tags" % (current, repo))
        return 0
    if not tags:
        print("远端 %s 暂无 tag；本地 kit_version=%s" % (repo, current))
        return 0
    latest = max(tags, key=_version_tuple)
    print("远端最新: %s | 本地 kit_version: %s" % (latest, current))
    if _version_tuple(latest) <= _version_tuple(current):
        print("已是最新版本，无需更新。")
        return 0
    ver = latest.lstrip("vV")
    print("有新版本可获取，按顺序执行：")
    print("  1) python -c \"import io,urllib.request,zipfile;u='https://codeload.github.com/%s/zip/refs/tags/%s';z=zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(u).read()));open('install.py','wb').write(z.read(next(n for n in z.namelist() if n.endswith('/scripts/install.py'))))\" " % (repo, latest))
    print("  2) python install.py --from https://github.com/%s --version %s --agent auto --force" % (repo, latest))
    print("  3) python ~/.vibe-workflow/cache/%s/scripts/upgrade_workflow.py --to %s --target <项目根>" % (ver, latest))
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    cmd = argv[1]
    args = argv[2:]
    if cmd in ("session-start", "user-prompt", "pre-write"):
        return hook_main(cmd)
    if cmd == "status":
        return cmd_status(args)
    if cmd == "check-entry":
        return cmd_check_entry(args)
    if cmd == "enter":
        return cmd_enter(args)
    if cmd == "approve":
        return cmd_approve(args)
    if cmd == "advance":
        return cmd_advance(args)
    if cmd == "freeze":
        return cmd_freeze(args)
    if cmd == "unfreeze":
        return cmd_unfreeze(args)
    if cmd == "review-add":
        return cmd_review_add(args)
    if cmd == "override":
        return cmd_override(args)
    if cmd == "pending-add":
        return cmd_pending(["add"] + args)
    if cmd == "pending-clear":
        return cmd_pending(["clear"] + args)
    if cmd == "pending-list":
        return cmd_pending(["list"] + args)
    if cmd == "reset-project":
        return cmd_reset_project(args)
    if cmd == "rename-project":
        return cmd_rename_project(args)
    if cmd == "block":
        return cmd_block(args)
    if cmd == "unblock":
        return cmd_unblock(args)
    if cmd == "ensure-fields":
        return cmd_ensure_fields(args)
    if cmd == "policy-add":
        return cmd_policy_add(args)
    if cmd == "finding-add":
        return cmd_finding_add(args)
    if cmd == "finding-set":
        return cmd_finding_set(args)
    if cmd == "bug-add":
        return cmd_bug_add(args)
    if cmd == "bug-approve":
        return cmd_bug_approve(args)
    if cmd == "bug-supersede":
        return cmd_bug_supersede(args)
    if cmd == "bug-recall":
        return cmd_bug_recall(args)
    if cmd == "manifest":
        return cmd_manifest(args)
    if cmd == "check-update":
        return cmd_check_update(args)
    if cmd == "check-exit":
        stage = args[0]
        st = load_state()
        graph = effective_graph(st, load_graph())
        probs = stage_exit_problems(stage, st, graph, run_checks=True)
        if not probs:
            print("OK: %s 完成条件已满足。" % stage)
            return 0
        print("未满足 %s 完成条件：" % stage)
        for p in probs:
            print("  - %s" % p)
        stop, code = _stop_line(probs)
        print(stop)
        return code
    print("未知命令: %s" % cmd, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
