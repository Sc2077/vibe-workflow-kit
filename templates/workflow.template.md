# 项目工作流（通用模板）

> 复制本文件到目标项目的 `project/workflow.md`，替换 `{{...}}` 占位符并按项目裁剪。
> 固定阶段与前置关系见 `project/stage_graph.yaml`；当前状态见 `project/project_state.yaml`；门禁脚本 `scripts/workflow_gate.py`。

## 阶段清单（标准版）

| 阶段 | 名称 | 前置 | 必交产物（缺失则不能批准） | 冻结项 | 门类型 |
| --- | --- | --- | --- | --- | --- |
| S0 | 项目初始化 | — | — | — | 机器 |
| S1 | 需求与验收标准 | S0 | `project/prd/PRD.md` | prd | 人工确认 |
| S2 | 方案与契约 | S1 | `project/contracts/api.md`、`project/contracts/data-model.md`、`project/architecture/ui-baseline.md` | contract、ui_baseline | 人工确认 |
| S3 | 分期与初版排期 | S2 | `project/plan/roadmap.md` | — | 人工确认 |
| S4 | 本期拆任务与开发计划 | S3 | `project/specs/S4-current-iteration.md` | — | 人工确认 |
| S5 | 编码与自校验 | S4 | `project/plan/progress.md`（且待同步文档为空） | — | 机器 |
| S6 | 测试门 | S5 | `project/tests/test-report.md` | — | 机器 |
| S7 | 独立只读审核 | S6 | `reviews/` 最新审核报告（PASS 或 PASS WITH GAPS 且 0 个未关闭阻塞项） | — | 审核门 |
| S8 | 人工测试验收 | S7 | `project/acceptance.md` | — | 人工门 |

迭代循环：S8 通过后执行 `advance` 进入下一迭代的 S4（iteration + 1，重走 S4–S8）。

### 状态枚举

- 阶段状态：`todo` / `doing` / `blocked` / `review` / `approved` / `done`
  - 进入 S7 自动置为 `review`；`block <stage> --reason "..."` 置 `blocked`，`unblock <stage>` 恢复。
- 审核发现状态（`reviews/findings.yaml`）：`open` / `fixed` / `verified` / `accepted_risk` / `rejected`
  - `accepted_risk` 必须由用户确认（`finding-set ... --status accepted_risk --by user`）。

### 阶段概念映射（参考口径 → 本项目阶段）

| 参考概念 | 本项目阶段 |
| --- | --- |
| S0 项目初始化 | S0 |
| S1 需求澄清与产品发现 | S1（产出 PRD，`freeze prd`） |
| S2 PRD 与范围冻结 | S1（冻结动作） |
| S3 领域契约与评估集 | S2（`freeze contract`）+ S4 规格测试与评估节（固定样本/评估集） |
| S4 架构/技术栈/UI 基线 | S2（`freeze ui_baseline`） |
| S5 P0 开发计划与任务拆分 | S3 分期 + S4 本期拆任务 |
| S6 逐阶段开发 | S5 编码与自校验 |
| S7 独立只读审核 | S6 测试门 + S7 独立审核 |
| S8 回归并进入下一阶段 | S7 复审 + S8 人工验收 → `advance` 下一迭代 |

## 每个阶段的输入 / 输出 / 完成判据

### S1 需求与验收标准
- 输入：`project/inputs/` 用户需求原文 / 访谈结论。
- 输出：`project/prd/PRD.md`（按 `workflow/templates/prd.template.md`）。
- 必填：每条需求 `R-xxx`、优先级、验收标准 `AC-xxx-x`（Given/When/Then）、明确不做项、非功能与隐私约束、待决问题。
- 完成判据：字段齐全 → 用户确认 → `freeze prd` → `approve S1 --by user` → `advance`。
- 禁止：PRD 未冻结前进入 S2 或写源码。

### S2 方案与契约
- 输入：冻结的 PRD。
- 输出：`project/contracts/api.md`、`project/contracts/data-model.md`、`project/architecture/ui-baseline.md`（有前端才写）。
- 完成判据：契约与 PRD 逐条可追溯 → 用户确认 → `freeze contract`、`freeze ui_baseline` → `approve S2 --by user` → `advance`。
- 禁止：契约未冻结前编码。

### S3 分期与初版排期
- 输入：PRD + 已冻结契约。
- 输出：`project/plan/roadmap.md`（P0/P1 分期、每期目标与验收范围、初版排期）。
- 完成判据：每期范围与退出标准明确、覆盖全部 P0 → 用户确认 → `approve S3 --by user` → `advance`。

### S4 本期拆任务与开发计划
- 输入：roadmap + PRD + 契约。
- 输出：`project/specs/S4-current-iteration.md`（可用 `workflow/templates/stage-spec.template.md` 全量模板或 `spec.template.md` 简化版）。
- 完成判据：任务可独立验证、每条 AC 有任务与测试点、文档同步清单已列 → 用户确认 → `approve S4 --by user` → `advance`。

### S5 编码与自校验
- 输入：S4 规格 + 冻结契约/基线。
- 输出：源码变更 + `project/plan/progress.md` + 涉及文档同步。
- 完成判据：类型检查/lint/针对性测试通过；AC 逐条核对；`pending_doc_sync` 为空；progress 更新。
- `approve S5 --by machine` → `advance`。

### S6 测试门
- 输入：S5 代码与进度。
- 输出：`project/tests/test-report.md`（命令、通过/失败数据、AC 覆盖映射；E2E 触发及原因）。
- 完成判据：自动化测试通过 + 按改动范围需要的 E2E 通过 + 每条 AC 有覆盖记录。
- `approve S6 --by machine` → `advance`。

### S7 独立只读审核
- 输入：S5/S6 产物、diff/清单、PRD/契约/规格。
- 协议：独立只读审核子代理（`reviews/` 外禁写）；结论按 `workflow/templates/review.template.md`。
- 审核前硬门：先运行 `bug-recall`，报告必须含「复用缺陷模式核查」章节并逐条给出结论。
- 审核发现写入 `reviews/findings.yaml`（`finding-add` / `finding-set`），P0/P1 全部 `verified` 或 `accepted_risk` 才能出审。
- 完成判据：`reviews.latest` 结论 PASS 或 PASS WITH GAPS 且 `open_blockers=0`、报告存在、台账无未关闭 P0/P1；审核结论绑定报告与证据 sha256（任意事后改动都会让门禁失效）。
- `review-add S7 --file reviews/S7-rN.md --verdict ... --open-blockers 0 --evidence reviews/manifest.txt` → `approve S7 --by machine` → `advance`。

### S8 人工测试验收
- 输出：`project/acceptance.md`。
- 完成判据：用户实际验收确认 → `approve S8 --by user` → `advance`（进入下一迭代 S4）或收尾。

## 文档同步映射（改什么 → 必须同步什么）

| 改动类型 | 权威文档 | 同步时机 |
| --- | --- | --- |
| 需求/范围/验收标准变化 | `project/prd/PRD.md`（先 `unfreeze prd`） | 变更开始时 |
| 接口/流式事件/数据模型/状态机变化 | `project/contracts/api.md` 或 `data-model.md`（先 `unfreeze contract`） | 编码前 |
| 技术栈/UI 风格变化 | `project/architecture/ui-baseline.md`（先 `unfreeze ui_baseline`） | 编码前 |
| 分期/排期调整 | `project/plan/roadmap.md` | 同批 |
| 任务拆分/计划调整 | `project/specs/S4-current-iteration.md` | 同批 |
| 代码行为变化 | 对应模块文档/API 文档/README + `project/plan/progress.md` | 任务完成条件内 |
| 窗口中断来不及同步 | `pending-add` 登记到 `pending_doc_sync` | 中断前 |

## 跳过与解冻（留痕规则）

- 前置不全但用户决定先做：`override <stage> --missing "..." --reason "..."` 后 `enter`。
- 改已冻结文件：用户确认 → `unfreeze <name> --reason "..."` → 修改 → 重新冻结并评估回退阶段。
- 人工门必须由用户确认后 `approve ... --by user`。
- 敏感路径（`project/gate_policy.yaml` 的 `confirm_sensitive_globs`）写入逐次向用户确认。

## 缺陷模式库（docs/bugs/）

- 开发修复 bug 后：`bug-add` 生成候选（`docs/bugs/candidates/`）→ 人工批准 `bug-approve <id> --by user` 入库并更新索引。
- 审核前召回：`bug-recall --paths ... --module ... --keywords ...`，只输出 Top-N，不整库注入；召回结果写入报告固定章节。
- 修复对应回归测试留在测试集；结论被推翻用 `bug-supersede` 保留旧记录并标注，不删除。
- 详见 `docs/bugs/README.md` 与 `workflow/templates/bug.template.md`。

## 门禁脚本速查

```bash
python scripts/workflow_gate.py status                 # 含 stop_reason 与固定退出码
python scripts/workflow_gate.py status --json          # 结构化状态/缺口/冻结/证据/停止原因表
python scripts/workflow_gate.py check-exit S6          # 执行冻结检查清单并校验阶段完成条件
python scripts/workflow_gate.py check-entry S2
python scripts/workflow_gate.py enter S2
python scripts/workflow_gate.py freeze prd
python scripts/workflow_gate.py unfreeze prd --reason "原因"
python scripts/workflow_gate.py approve S1 --by user
python scripts/workflow_gate.py advance
python scripts/workflow_gate.py block S5 --reason "原因"; python scripts/workflow_gate.py unblock S5
python scripts/workflow_gate.py review-add S7 --file reviews/S7-r1.md --verdict PASS --open-blockers 0 --evidence reviews/manifest.txt
python scripts/workflow_gate.py finding-add RV-S7-01 --level P1 --title "..." --evidence "..."
python scripts/workflow_gate.py finding-set RV-S7-01-P1-01 --status verified --evidence "..."
python scripts/workflow_gate.py bug-recall --paths "{{CODE_ROOTS}}/..." --module "..." --keywords "..."
python scripts/workflow_gate.py bug-add --title "..." --defect-type "..." --module "..." --path "..." --keywords "..."
python scripts/workflow_gate.py bug-approve BUG-CAND-01 --by user
python scripts/workflow_gate.py bug-supersede BUG-001 --reason "..."
python scripts/workflow_gate.py manifest > reviews/manifest.txt
python scripts/workflow_gate.py override S5 --missing "..." --reason "..."
python scripts/workflow_gate.py pending-add "..."; python scripts/workflow_gate.py pending-clear 1
python scripts/workflow_gate.py policy-add code_roots "{{CODE_ROOTS}}"
```

## 冻结检查清单与审核证据

- 阶段可在 `stage_graph.yaml` 声明 `checks:`（固定 argv 列表或字符串，不允许 shell 元字符）；`approve` / `advance` / `check-exit` 实际执行，任何一条失败即阻断。清单哈希随 `freeze` 绑定进 `checks_sha256`，改清单需 `unfreeze` 后重走。
- `review-add` 自动绑定审核报告 `report_sha256`，并支持 `--evidence <path>` 重复登记证据文件哈希；可在 `gate_policy.yaml` 配 `required_evidence` 按阶段强制必需证据。
- 任何门禁拒绝都输出封闭 `STOP_REASON` 与固定退出码；`status --json` 给出结构化缺口、证据与允许的停止原因集合。

## Hook 说明（`.qoder/settings.json`）

- `SessionStart`：注入阶段、next_action、缺口、冻结、待同步文档、最新审核。
- `UserPromptSubmit`：每次提问注入简短状态提醒。
- `PreToolUse(Write|Edit|MultiEdit|NotebookEdit)`：
  - 状态/规则/台账文件（`project_state.yaml`、`stage_graph.yaml`、`gate_policy.yaml`、`reviews/findings.yaml`、`docs/bugs/index.yaml`）→ deny；
  - 审核子代理 → 只允许写 `reviews/` 下报告，其余写入 deny；
  - 已冻结文件 → deny；
  - `code_roots`（如 `{{CODE_ROOT}}`）源码 → 非 S5 或前置不全 ask（用户选跳过=allow 并留痕 / 拒绝=补齐）；
  - 敏感路径 → ask。
- 局限：Hook 只拦写文件工具，无法拦 `Bash` 直接改文件；外部 CI/pre-commit 兜底可选。

## 子代理使用约定

- 只用于：独立只读审核、并行测试用例生成（`workflow/templates/testcases.template.md`）、固定样本回归。
- 不把设计/开发/审核/验证机械拆成串行子代理；主窗口负责协调与状态推进。
- 审核子代理只写 `reviews/`；若其识别字段不可用则完全只读、结论由主窗口落盘。

## 模板位置

- `workflow/templates/workflow.template.md`
- `workflow/templates/prd.template.md`
- `workflow/templates/stage-spec.template.md`
- `workflow/templates/spec.template.md`
- `workflow/templates/roadmap.template.md`
- `workflow/templates/review.template.md`
- `workflow/templates/bug.template.md`
- `workflow/templates/testcases.template.md`
