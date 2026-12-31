---
name: vibe-workflow
description: 带阶段门禁的 Spec 驱动开发流程操作手册。当项目里有 {隔离目录}/workflow.md、{隔离目录}/project_state.yaml（默认 project/，撞名时为 workflow-state/）时使用：核对当前阶段与前置缺口、按阶段模板写 PRD/契约/规格/审核报告、用 scripts/workflow_gate.py 推进状态、处理冻结/解冻/跳过/待同步文档。用户问“接下来做什么/进度如何/进入下一阶段”时也应使用。
---

# vibe-workflow 操作手册（S0–S8 阶段门禁）

> 本 Skill 只提供方法；硬门禁由项目里的 `scripts/workflow_gate.py` 与各 Agent 的 Hook/规则配置执行。
> 产物路径默认在 `project/`，已有项目发生撞名时隔离目录为 `workflow-state/`（见 `.vibe-workflow-state-dir`）；一律以本项目 `stage_graph.yaml` 的路径与 `profile` 为准。

## 接入与升级（在项目尚未初始化时）

1. 通用安装（从 GitHub 按 tag 装入口，自动探测 WorkBuddy / Claude / Qoder / Cursor）：
   `python install.py --from https://github.com/Sc2077/vibe-workflow-kit --version v1.3.0 --agent auto`
2. 初始化当前项目（自动识别新/旧项目，零覆盖）：
   `python ~/.vibe-workflow/cache/1.3.0/scripts/workflow_init.py --auto-detect`
3. 主动查新：`python scripts/workflow_gate.py check-update`（离线不阻断）；
4. 后续升级：`python install.py --from https://github.com/Sc2077/vibe-workflow-kit --version <版本> --agent auto --force` 后执行 `python ~/.vibe-workflow/cache/<版本去掉v>/scripts/upgrade_workflow.py --to <版本>`；**不自动更新**，显式执行。

## 0. 任何回答前的固定动作

1. 运行 `python scripts/workflow_gate.py status`（或读 `project/project_state.yaml`），拿到当前阶段、状态、缺口、next_action；
2. 读 `project/workflow.md` 里当前阶段的输入/输出/完成判据；
3. 用户问“接下来做什么 / 进度”时：先回答当前阶段与缺口，再给下一步建议；不得跳过阶段或凭印象推进。

## 1. 阶段与门禁一览

| 阶段 | 做什么 | 通过条件 | 命令顺序 |
| --- | --- | --- | --- |
| S0 | 初始化 | `workflow_gate.py` 就绪、状态文件生成 | `init` 已完成 |
| S1 | 需求+验收标准+明确不做项 | PRD 齐全、用户确认 | 写 `project/prd/PRD.md` → `freeze prd` → `approve S1 --by user` → `advance` |
| S2 | 轻量方案/API/数据契约/UI 基线 | 契约与基线齐全、用户确认 | 写 `contracts/api.md`、`contracts/data-model.md`、`architecture/ui-baseline.md` → `freeze contract` → `freeze ui_baseline` → `approve S2 --by user` → `advance` |
| S3 | 分期与初版排期 | 覆盖 P0、每期退出标准明确 | 写 `project/plan/roadmap.md` → `approve S3 --by user` → `advance` |
| S4 | 本期任务拆分与开发计划 | 任务/AC/测试点齐全、用户确认 | 写 `project/specs/S4-current-iteration.md` → `approve S4 --by user` → `advance` |
| S5 | 编码+自校验+文档同步 | 类型/lint/针对性测试过、文档同步、progress 更新、无待同步 | 写代码与文档 → 写 `project/plan/progress.md` → `approve S5 --by machine` → `advance` |
| S6 | 测试门 | 自动化测试过 + 按需 E2E + AC 覆盖映射 | 写 `project/tests/test-report.md` → `approve S6 --by machine` → `advance` |
| S7 | 独立只读审核 | `bug-recall` 已执行、报告含核查章节、P0/P1 已关闭 | `bug-recall` → 审核窗口写 `reviews/S7-rN.md` → `finding-add`/`finding-set` → `review-add S7 ...` → `approve S7 --by machine` → `advance` |
| S8 | 人工测试验收 | 用户实际验收确认 | 写 `project/acceptance.md` → `approve S8 --by user` → `advance`（下一迭代 S4） |

## 2. 逐阶段写法要点

### S1 写 PRD（`workflow/templates/prd.template.md`）
- 必须包含：背景目标、范围（P0/P1/明确不做）、需求点 `R-xxx`（优先级/描述/验收标准 `AC-xxx-x` Given-When-Then）、非功能与隐私约束、待决问题、变更记录。
- 验收标准必须可观察、可测试；避免“体验好/性能佳”这类不可验证描述。
- 用户确认后：`freeze prd`（记录 hash）→ `approve S1 --by user` → `advance`。
- PRD 冻结后不可直接改；需求变化先向用户确认 → `unfreeze prd --reason "..."` → 修改 → 重新冻结/批准。

### S2 写契约与 UI 基线
- `contracts/api.md`：接口列表、请求/响应结构、流式事件、错误码。
- `contracts/data-model.md`：实体、字段、状态机/流转、存储与删除策略。
- `architecture/ui-baseline.md`：前端技术栈、页面结构基线、整体视觉风格（后续阶段只细化页面/组件/状态，不重定风格）。
- 全部冻结后才允许进入 S5 写源码。

### S3 / S4 计划与拆解
- S3 只定分期与初版排期；S4 按 `workflow/templates/spec.template.md` 拆本期任务。
- 每个任务必须映射到 `R-xxx` / `AC-xxx-x`，并写清涉及文件、测试点、文档同步项、明确不做项。

### S5 编码与自校验（最易漂移的地方）
- 只改规格范围内的文件；不擅自改冻结契约/PRD/UI 基线。
- 写完代码立即写/改对应文档与 `project/plan/progress.md`；文档同步算任务完成条件。
- 自校验只做机器可判项：类型检查、lint、针对性测试、文档同步；不要自判“需求无遗漏”（交 S6 测试映射 + S7 审核）。
- 窗口可能被迫中断：结束前若文档未同步，立刻 `python scripts/workflow_gate.py pending-add "待同步内容"`；下个窗口先处理它。
- 遇到 Hook 弹窗 ask：把缺失前置与两个选项（允许=跳过并需 override 留痕 / 拒绝=先补齐）告诉用户；用户允许后执行 `override S5 --missing "..." --reason "用户确认跳过"`。
- 写 `src/` 且当前不在 S5 或前置不全时会被门禁拦截；不要尝试直接改 `project_state.yaml` 绕过（会被 deny）。

### S6 测试门
- 记录执行的命令、通过/失败数量、每条 AC 对应的测试。
- E2E 按改动范围触发：涉及端到端主流程/前端交互时必须跑；纯内部小改动可不跑，但要在报告里写明原因。
- 失败则回到 S5 修复并更新 progress，不要直接把 S6 标通过。

### S7 独立只读审核
- 硬门 1：先运行 `python scripts/workflow_gate.py bug-recall --paths "..." --module "..." --keywords "..."`，报告必须含「复用缺陷模式核查」章节并对每条召回给结论（已核查 / 不适用+理由），否则 `review-add` 拒绝。
- 硬门 2：用 `finding-add <RV-id> --level P0|P1|P2 ...` 登记发现，`finding-set ... --status open|fixed|verified|accepted_risk|rejected` 流转；P0/P1 未全部 `verified`/`accepted_risk` 不能通过 S7，`accepted_risk` 需用户确认。
- 使用只读审核角色（独立上下文，禁写源码/契约/数据，只写 `reviews/` 报告）。
- 按 `workflow/templates/review.template.md` 输出：验收标准逐条判定（带证据）、契约/文档同步核对、P0/P1/P2 问题清单、阻塞项关闭表、未验证项、裁决。
- 有不通过项：`review-add S7 --file reviews/S7-rN.md --verdict FAIL --open-blockers N`，回 S5 修复（必要时用 `enter S5` 或说明返工），修完基于新 diff 复审，轮次 `round+1`。
- 通过后 `review-add S7 --file ... --verdict PASS --open-blockers 0 --evidence reviews/manifest.txt`（自动绑定报告 sha256，可重复传 `--evidence`）→ `approve S7 --by machine` → `advance`。
- 不接收执行者的口头结论；只看代码、diff、测试与文档证据。
- 所有门禁拒绝输出封闭 `STOP_REASON` 与固定退出码；`status --json` 给结构化缺口与证据状态。

### S8 人工验收
- 写 `project/acceptance.md`：验收用例、用户实际操作结果、遗留问题、是否允许进入下一迭代。
- 必须用户实际验收确认后才 `approve S8 --by user` → `advance`。

## 3. 子代理边界

- 允许：独立只读审核、并行测试用例生成、固定样本回归。
- 不把设计/开发/审核/验证机械拆成串行子代理；主窗口负责状态推进与向用户确认。

## 4. 汇报模板

- 阶段与状态：`S? 名称 status`
- 本次产物：改了哪些文件 / 完成了哪些 R/AC/T
- 门禁结果：`workflow_gate.py status` 输出摘要；缺口与待同步项
- 下一步与需用户决策点（补齐/跳过/确认/验收）
