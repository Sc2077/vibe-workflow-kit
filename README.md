# vibe-workflow-kit

带阶段门禁（S0–S8）的 Spec 驱动开发工作流工具包。**核心与编程 Agent 无关**：项目内的 Markdown/YAML 文档、一个仅依赖 Python 标准库的门禁脚本；各 Agent 只是通过薄适配层接入。

## 快速开始（两条命令）

```bash
# 1) 安装入口（每台开发机一次；从 GitHub 按 tag 拉取，自动探测已装 Agent）
curl -fsSL https://raw.githubusercontent.com/Sc2077/vibe-workflow-kit/v1.3.1/scripts/install.py -o install.py
python install.py --from https://github.com/Sc2077/vibe-workflow-kit --version v1.3.1 --agent auto

# 2) 在目标项目根目录初始化（自动识别新/旧项目，零覆盖）
python ~/.vibe-workflow/cache/1.3.1/scripts/workflow_init.py --auto-detect
```

如果第 1 步的 `curl` 在某些网络环境报 TLS 握手失败（如 Windows schannel 无法访问 `raw.githubusercontent.com`），改用下面任一备用方式获取 `install.py`，再执行同一条 `python install.py ...`：

```bash
# 备用 A：从 GitHub 仓库页面直接下载 scripts/install.py 到本地
# 备用 B：从 tag 归档提取（走 codeload，纯 Python）
python -c "import io,urllib.request,zipfile;u='https://codeload.github.com/Sc2077/vibe-workflow-kit/zip/refs/tags/v1.3.1';z=zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(u).read()));open('install.py','wb').write(z.read(next(n for n in z.namelist() if n.endswith('/scripts/install.py'))))"
```

装了 Skill 的 Agent 里也可以用 `/vibe-workflow init` 触发第 2 步。初始化后项目**自包含**，日常运行只依赖项目内的 `AGENTS.md`、`{隔离目录}/workflow.md` 与 `scripts/workflow_gate.py`，不再需要网络或 GitHub。

## 自动识别与零覆盖

`workflow_init.py --auto-detect` 会自行判断：

| 探测项 | 行为 |
| --- | --- |
| 已初始化（存在任一 `project_state.yaml`） | 不重跑 init，提示运行 `status` 或 `upgrade_workflow.py` |
| 空目录 / 无代码 | 选 `standard` 档，生成全套骨架，从 S1 起草 PRD 起步 |
| 已有代码与文档 | 选 `incremental` 档（跳过 S3 排期），推断代码根、列出已有文档，仅写入缺失文件，**不覆盖任何业务文档** |
| 命中 `project/` 同名门禁产物 | 自动改隔离目录为 `workflow-state/` 并写 `.vibe-workflow-state-dir` 指针，旧文件完全不被门禁认作自己的产物 |
| 已装 Agent | 写入对应入口与 Hook，合并配置而不覆盖已有条目 |

可用 `--profile standard|incremental|maintenance` 显式覆盖：`maintenance` 跳过 S1–S3、从 S4 起步并关闭严格结构校验，适合小改/热修；`standard` 与 `incremental` 默认开启轻量结构校验。

已有项目接入时**不需要清洗或转换旧文档**：旧文件留在 `docs/` / `README.md` 原样不动，作为 `{隔离目录}/inputs/` 的背景输入；新规范产物只覆盖本期范围，用链接指向历史档案。初始化必须生成的只有 3 个工作流运行文件（`project_state.yaml`、`stage_graph.yaml`、`gate_policy.yaml`），其余按阶段和按需具备。

## 目录

```text
vibe-workflow-kit/
├── README.md
├── LICENSE / .gitignore
├── SKILL.md 或 skills/vibe-workflow/SKILL.md   # 通用操作手册入口
├── scripts/
│   ├── install.py                 # 通用安装器：按 tag 拉 kit、探测 Agent、写入口
│   ├── workflow_init.py           # 自动探测 + 零覆盖初始化
│   ├── upgrade_workflow.py        # 显式版本升级 + 备份 + 回滚
│   └── workflow_gate.py           # 门禁 CLI + hook 入口（纯标准库）
├── templates/                     # 唯一模板源（配置模板 + 8 个文档模板）
├── adapters/                      # 各 Agent 的 Hook / 规则适配模板
│   ├── workbuddy/settings.json.tmpl
│   ├── qoder/settings.json.tmpl
│   ├── claude/CLAUDE.md.tmpl
│   ├── cursor/vibe-workflow.mdc.tmpl
│   └── bugs-README.md.tmpl
└── examples/
    └── mock-interview-requirements.md  # 虚构体验用原始需求输入（无密钥/业务数据）
```

## 跨 Agent 支持

| Agent | 入口 | 事件级 Hook |
| --- | --- | --- |
| WorkBuddy | `~/.workbuddy/skills/vibe-workflow/SKILL.md` | `.workbuddy/settings.json` |
| Claude Code | `~/.claude/skills/vibe-workflow/SKILL.md` | `.claude/settings.json` |
| Qoder | `AGENTS.md` 自动加载 | `.qoder/settings.json` |
| Cursor | `.cursor/rules/vibe-workflow.mdc` | 规则常驻 |
| 其他任意 Agent | 项目根 `AGENTS.md` | 无等价 Hook 时降级为手动 `status` + CLI 门禁 |

真正跨 Agent 通用的是 **`AGENTS.md` + 一条 CLI 命令**，Skill 只是各平台上的入口外壳。换 Agent 不需要重新初始化项目，只需重装对应适配层。

Hook 命令写入**项目内绝对路径**（WorkBuddy / Qoder 执行 hook 时工作目录不一定是项目根）；重复执行 `install.py --force` 或 `workflow_init.py` 会自动归一化旧版相对路径条目并去重，保留其他 Agent 的 hook。

## 主动获取更新与回滚

**不自动更新**：状态文件记录 `kit_version`，需要主动查新并显式升级。三步：

```bash
# 1) 主动查远端最新 tag（离线时只提示不阻断；支持 --repo / --timeout 或 VIBE_WORKFLOW_REPO）
python scripts/workflow_gate.py check-update

# 2) 拉新 tag 到本机缓存并刷新入口（--force 只覆盖 kit 自己安装的 Skill/规则，Hook 条目仍合并去重）
python install.py --from https://github.com/Sc2077/vibe-workflow-kit --version v1.3.1 --agent auto --force

# 3) 升级已接入项目的资产（跟随 .vibe-workflow-state-dir 指针，兼容 project/ 与 workflow-state/）
python ~/.vibe-workflow/cache/1.3.1/scripts/upgrade_workflow.py --to v1.3.1 --target <项目根>
```

`upgrade` 仅替换 kit 自身资产（`scripts/workflow_gate.py`、`workflow/templates/`），升级前备份到 `.vibe-workflow/backups/<旧版本>/`；**不重装入口、不重跑 init、不触碰业务文档与阶段/冻结/审核记录**，支持按备份回滚。

## 门禁设计要点

- **只拦受保护动作**：状态/规则/台账文件 deny、已冻结文件 deny、源码非 S5 或前置不全 ask、敏感路径 ask；
- **版本化冻结**：`freeze` 记录 SHA-256，被改会要求 `unfreeze` 并评估回退；
- **人工门不可自批**：S1/S2/S3/S4/S8 必须 `--by user`；
- **文档同步是完成条件**：`pending_doc_sync` 非空不能过 S5；
- **S7 双硬门**：`bug-recall` 召回与「复用缺陷模式核查」章节校验、`finding-add`/`finding-set` 台账（P0/P1 全关闭）；
- **轻量结构校验**（`standard` / `incremental` 默认开启）：S1 校验 PRD 的 `R-xxx`、`AC-xxx-x`、Given/When/Then、明确不做项；S4 校验同行 `R→AC→T` 映射；S6 校验 `ac-coverage.md` 的 AC 集合与 PRD 对齐；`maintenance` 档可关闭；
- **profile 分支**：`stage_graph.yaml` 的 `profiles:` 定义 `skip_stages` / `skip_artifacts` / `skip_freezes` / `strict_doc_schema` / `start_stage`，门禁按状态文件的 `profile` 在内存中裁剪，不改写磁盘配置；
- **冻结检查清单**：阶段可在 `stage_graph.yaml` 声明 `checks:`（固定 argv、不经 shell、禁用 shell 元字符），`approve` / `advance` / `check-exit` 实际执行，失败即阻断；清单摘要随 `freeze` 绑定进 `checks_sha256`，改动清单需 `unfreeze` 后重走；
- **审核证据绑定**：`review-add` 自动记录报告 `report_sha256` 并打 `evidence_bound` 标记，支持 `--evidence <path>` 重复登记证据文件哈希，可在 `gate_policy.yaml` 配 `required_evidence` 按阶段强制必需证据；报告或证据事后被改，门禁立即失效（升级前的历史审核记录默认静默兼容，配置 `required_evidence` 后需重新登记）；
- **封闭停止原因**：任何门禁拒绝都输出 `STOP_REASON=<CODE> exit=<N>`，`status --json` 返回结构化缺口、证据与允许的停止原因集合。

### 停止原因与固定退出码

| STOP_REASON | exit | 含义 |
| --- | --- | --- |
| `OK` | 0 | 完成条件满足 |
| `GATE_UNMET` | 1 | 通用门禁未满足 |
| `ENTRY_MISSING` | 3 | 前置阶段未完成 |
| `CHECK_FAILED` | 4 | 冻结检查清单执行失败 |
| `EVIDENCE_INVALID` | 5 | 审核报告/证据缺失或哈希失效 |
| `REVIEW_BLOCKED` | 6 | 审核结论或阻塞项未通过 |
| `PENDING_DOC_SYNC` | 7 | 有待同步文档 |
| `HUMAN_GATE_REQUIRED` | 8 | 人工门需要 `--by user` |
| `FREEZE_INVALID` | 9 | 冻结文件或检查清单被修改 |
| `DOC_SCHEMA_INVALID` | 10 | `R→AC→T` 结构校验未通过 |
| `MISSING_ARTIFACT` | 11 | 阶段产物缺失或为空 |

### 设计取舍

- **不做技能货架**：只维护一条阶段状态机、3 个控制文件与按需模板，不堆「怎么编码/怎么调试」的能力集合；
- **触发必须确定性**：阶段推进靠 hook 注入 + 写前拦截 + CLI 硬门，不依赖模型根据 skill 描述自行判断「要不要走流程」；
- **扩展加硬现有门、不加默认功能**：新能力优先做成可选配置（如 `checks` / `required_evidence`），不进入默认主路径。

## 已知限制

- Hook 只拦写文件工具，无法拦 `Bash` 直接改文件；团队可加 CI / pre-commit 兜底；
- 嵌入式 YAML 子集仅支持本项目生成的写法，勿用 tab、锚点或复杂 flow 语法手改状态文件；
- 门禁目标是防 AI 走错或漏步骤，不是防人恶意篡改。
