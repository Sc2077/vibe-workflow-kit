# 项目工作流 — {{PROJECT_NAME}}

> 固定阶段与前置关系见 `{{STATE_DIR}}/stage_graph.yaml`；当前状态见 `{{STATE_DIR}}/project_state.yaml`。
> 本文件是人和 AI 的操作手册；门禁脚本是 `scripts/workflow_gate.py`。

## 阶段清单（标准版）

| 阶段 | 名称 | 前置 | 必交产物（缺失则不能批准） | 冻结项 | 门类型 |
| --- | --- | --- | --- | --- | --- |
| S0 | 项目初始化 | — | — | — | 机器 |
| S1 | 需求与验收标准 | S0 | `{{STATE_DIR}}/prd/PRD.md` | prd | 人工确认 |
| S2 | 方案与契约 | S1 | `{{STATE_DIR}}/contracts/api.md`、`{{STATE_DIR}}/contracts/data-model.md`、`{{STATE_DIR}}/architecture/ui-baseline.md` | contract、ui_baseline | 人工确认 |
| S3 | 分期与初版排期 | S2 | `{{STATE_DIR}}/plan/roadmap.md` | — | 人工确认 |
| S4 | 本期拆任务与开发计划 | S3 | `{{STATE_DIR}}/specs/S4-current-iteration.md` | — | 人工确认 |
| S5 | 编码与自校验 | S4 | `{{STATE_DIR}}/plan/progress.md`（且待同步文档为空） | — | 机器 |
| S6 | 测试门 | S5 | `{{STATE_DIR}}/tests/test-report.md` | — | 机器 |
| S7 | 独立只读审核 | S6 | `reviews/` 最新审核报告（PASS 或 PASS WITH GAPS 且 0 个未关闭阻塞项） | — | 审核门 |
| S8 | 人工测试验收 | S7 | `{{STATE_DIR}}/acceptance.md` | — | 人工门 |

迭代循环：S8 通过后执行 `advance` 会进入下一迭代的 S4（iteration + 1，重走 S4–S8）。

## 每个阶段的输入 / 输出 / 完成判据

### S1 需求与验收标准
- 输入：`{{STATE_DIR}}/inputs/` 用户需求原文 / 访谈结论。
- 输出：`{{STATE_DIR}}/prd/PRD.md`（按 `workflow/templates/prd.template.md`）。
- 必填：每条需求 `R-xxx`、优先级、验收标准 `AC-xxx-x`（Given/When/Then）、明确不做项、非功能与隐私约束、待决问题。
- 完成判据：以上字段齐全 → 用户确认 → `freeze prd` → `approve S1 --by user` → `advance`。
- 禁止：在 PRD 未冻结前进入 S2 或写源码。

### S2 方案与契约
- 输入：冻结的 PRD。
- 输出：`{{STATE_DIR}}/contracts/api.md`（API/流式事件/错误约定）、`{{STATE_DIR}}/contracts/data-model.md`（数据模型/状态机/存储）、`{{STATE_DIR}}/architecture/ui-baseline.md`（技术栈与 UI 风格基线；有前端才写）。
- 完成判据：契约与 PRD 逐条可追溯 → 用户确认 → `freeze contract`、`freeze ui_baseline` → `approve S2 --by user` → `advance`。
- 禁止：契约未冻结前编码；S2 之后 UI 风格只在规格里细化页面/组件/状态，不重定风格。

### S3 分期与初版排期
- 输入：PRD + 已冻结契约。
- 输出：`{{STATE_DIR}}/plan/roadmap.md`（P0/P1 分期、每期目标与验收范围、初版排期）。
- 完成判据：每期有明确范围与退出标准，覆盖全部 P0 需求 → 用户确认 → `approve S3 --by user` → `advance`。

### S4 本期拆任务与开发计划
- 输入：roadmap + PRD + 契约 + `{{STATE_DIR}}/workflow.md`。
- 输出：`{{STATE_DIR}}/specs/S4-current-iteration.md`（按 `workflow/templates/spec.template.md` 的简化版：目标/非目标、任务 `T-xxx` 与对应 `R-xxx`/`AC-xxx-x`、涉及文件、测试点、文档同步清单、明确不做项）。
- 完成判据：任务可独立验证、每条 AC 有对应任务与测试点、文档同步清单已列 → 用户确认 → `approve S4 --by user` → `advance`。

### S5 编码与自校验
- 输入：S4 规格 + 冻结契约/基线。
- 输出：源码变更 + `{{STATE_DIR}}/plan/progress.md`（任务勾选与证据）；涉及的权威文档同步。
- 完成判据（缺一不可）：
  1. 类型检查 / lint / 针对性测试通过；
  2. 每条验收标准逐条核对，无法自判的“需求是否遗漏”交 S6 测试与 S7 审核；
  3. 改动涉及的权威文档已同步，`pending_doc_sync` 为空；
  4. `{{STATE_DIR}}/plan/progress.md` 已更新。
- 自校验通过后执行 `approve S5 --by machine` → `advance` 进入 S6。
- 若窗口被迫中断：先运行 `pending-add "待同步文档/内容"` 留痕；下个窗口首屏会看到该提示，未清空前 S5 不能通过。

### S6 测试门
- 输入：S5 代码与进度。
- 输出：`{{STATE_DIR}}/tests/test-report.md`（命令、通过/失败数据、AC 覆盖映射；E2E 是否触发及原因）。
- 完成判据：自动化测试通过 + 按改动范围需要的 E2E 通过 + 每条 AC 有测试覆盖记录。
- 执行 `approve S6 --by machine` → `advance`。
- 说明：E2E 按改动范围触发（涉及端到端主流程/UI 交互时必跑），不要求每个小改动都跑全量 E2E。

### S7 独立只读审核
- 输入：S5/S6 产物、diff、PRD/契约/规格。
- 协议：由独立只读审核角色执行（例如 Qoder 自定义审核 Agent，禁写工具）；只允许写 `reviews/` 报告，不改源码/契约/数据；结论用 `workflow/templates/review.template.md`；阻塞项回 S5 修复，修复后基于新 diff 复审。
- 硬门 1（缺陷模式召回）：审核前执行 `python scripts/workflow_gate.py bug-recall --paths "..." --module "..." --keywords "..."`；报告必须含「复用缺陷模式核查」章节并对召回记录逐条给结论，否则 `review-add` 拒绝。
- 硬门 2（发现台账）：`finding-add` 登记发现，`finding-set` 流转状态；P0/P1 未全部 `verified`/`accepted_risk` 不能通过 S7（`accepted_risk` 需用户确认）。
- 完成判据：最新审核记录在 `reviews.latest`，结论为 PASS 或 PASS WITH GAPS，且未关闭阻塞项为 0，报告文件存在且 `report_sha256` / 证据哈希与磁盘一致，台账无未关闭 P0/P1。
- 记录命令：`python scripts/workflow_gate.py review-add S7 --file reviews/S7-rN.md --verdict PASS --open-blockers 0 --evidence reviews/manifest.txt`，然后 `approve S7 --by machine` → `advance`。

### S8 人工测试验收
- 输入：通过 S7 的增量。
- 输出：`{{STATE_DIR}}/acceptance.md`（人工验收用例、结果、遗留问题与是否允许进入下一迭代）。
- 完成判据：用户实际验收并确认 → `approve S8 --by user` → `advance`（进入下一迭代 S4）或收尾。

## 文档同步映射（改什么 → 必须同步什么）

| 改动类型 | 权威文档 | 同步时机 |
| --- | --- | --- |
| 需求/范围/验收标准变化 | `{{STATE_DIR}}/prd/PRD.md`（需先 `unfreeze prd`，记变更原因，重走 S1 确认） | 变更开始时 |
| 接口/流式事件/数据模型/状态机变化 | `{{STATE_DIR}}/contracts/api.md` 或 `data-model.md`（先 `unfreeze contract`） | 编码前 |
| 技术栈/UI 风格变化 | `{{STATE_DIR}}/architecture/ui-baseline.md`（先 `unfreeze ui_baseline`） | 编码前 |
| 分期/排期调整 | `{{STATE_DIR}}/plan/roadmap.md` | 同批 |
| 任务拆分/计划调整 | `{{STATE_DIR}}/specs/S4-current-iteration.md` | 同批 |
| 代码行为变化 | 对应模块文档/API 文档/README + `{{STATE_DIR}}/plan/progress.md` | 任务完成条件内（不算独立后置任务） |
| 窗口中断来不及同步 | 用 `pending-add` 登记到 `pending_doc_sync` | 中断前 |

原则：只卡权威文档；进行中的短暂不同步是正常的，越过阶段检查点/窗口交接时不同步是有害的。

## 跳过与解冻（留痕规则）

- 进入某阶段前置不全但用户决定先做：`override <stage> --missing "缺什么" --reason "用户确认跳过原因"`，再 `enter` 或继续；记录会留在状态文件并在 SessionStart 注入中可见。
- 改已冻结文件：用户确认 → `unfreeze <name> --reason "原因/CR"` → 修改 → 重新确认冻结并评估是否需要回退重走受影响阶段。
- 人工门（S1/S2/S3/S4/S8）的 `approve` 必须由用户确认后写 `--by user`，AI 不得自行宣称用户已确认。
- 敏感路径（`{{STATE_DIR}}/gate_policy.yaml` 的 `confirm_sensitive_globs`，如隐私/记忆写入/评分规则/prompt）写入时门禁逐次弹窗要求用户确认。

## 门禁脚本速查

```bash
python scripts/workflow_gate.py status                 # 看阶段/冻结/缺口/下一步/stop_reason
python scripts/workflow_gate.py status --json          # 结构化状态/缺口/证据/停止原因集合
python scripts/workflow_gate.py check-exit S6          # 执行冻结检查清单并校验阶段完成条件
python scripts/workflow_gate.py check-entry S2         # 仅校验前置（不通过退出码 3）
python scripts/workflow_gate.py enter S2
python scripts/workflow_gate.py freeze prd
python scripts/workflow_gate.py unfreeze prd --reason "原因"
python scripts/workflow_gate.py approve S1 --by user
python scripts/workflow_gate.py advance
python scripts/workflow_gate.py review-add S7 --file reviews/S7-r1.md --verdict PASS --open-blockers 0 --evidence reviews/manifest.txt
python scripts/workflow_gate.py override S5 --missing "..." --reason "..."
python scripts/workflow_gate.py pending-add "..."
python scripts/workflow_gate.py pending-clear 1
```

## Hook 说明（.qoder/settings.json）

- `SessionStart`：注入当前阶段、next_action、前置缺口、冻结、待同步文档；新窗口首屏即可看到。
- `UserPromptSubmit`：每次提问注入简短状态提醒，降低“答下一步却不看清单”的概率。
- `PreToolUse(Write|Edit|MultiEdit|NotebookEdit)`：只拦受保护动作——状态/规则文件（deny）、已冻结文件（deny）、`code_roots` 源码（前置不全或不在 S5 时 ask，由用户选择允许=跳过并留痕 / 拒绝=先补齐）、敏感路径（ask）。普通文档读写不拦。
- 未初始化状态文件的项目/目录：脚本静默放行（no-op）。
- 状态迁移门（approve/advance）在 CLI 里强制执行；不挂 Stop。

## 子代理使用约定

- 只用于：独立只读审核、并行测试用例生成、固定样本回归。
- 不把设计/开发/审核/验证机械拆成串行子代理；主窗口负责协调与状态推进。
- 审核报告由审核窗口写 `reviews/`（或返回文本由主窗口落盘 `reviews/`）。

## 模板位置

- `workflow/templates/prd.template.md`
- `workflow/templates/spec.template.md`
- `workflow/templates/roadmap.template.md`
- `workflow/templates/review.template.md`
