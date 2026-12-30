# AGENTS.md — {{PROJECT_NAME}} 工作流硬规则

> 阶段定义与详尽清单见 `{{STATE_DIR}}/workflow.md`；当前状态见 `{{STATE_DIR}}/project_state.yaml`。

## 每次会话开始

1. 读 `{{STATE_DIR}}/project_state.yaml`（或运行 `python scripts/workflow_gate.py status`）确认当前阶段与 next_action；
2. 读 `{{STATE_DIR}}/workflow.md` 当前阶段的输入/输出/完成判据；
3. 用户问“接下来做什么 / 进度”时，先核对阶段清单与缺口，再回答，不得凭印象推进。

## 阶段门禁（必须遵守）

- 阶段与前置关系固定在 `{{STATE_DIR}}/stage_graph.yaml`，不得自行跳阶段或重排；
- 进入阶段前用 `python scripts/workflow_gate.py check-entry <stage>` 校验；缺前置时暂停，列出缺失项，让用户选择“补齐前置”或“跳过”（跳过须执行 `override` 留痕）；
- 禁止直接编辑 `{{STATE_DIR}}/project_state.yaml`、`{{STATE_DIR}}/stage_graph.yaml`、`{{STATE_DIR}}/gate_policy.yaml`、`reviews/findings.yaml`、`docs/bugs/index.yaml`（只能通过 `scripts/workflow_gate.py` 命令修改）；
- 写 `src/` 等源码必须处于 S5 且 S4 已通过；被 Hook 拦截弹窗时，把缺失项与“允许=跳过 / 拒绝=补齐”的选项告诉用户，由用户决定；用户允许后执行 `override S5 --missing "..." --reason "用户确认跳过"` 留痕；
- 冻结文件（PRD、契约、UI 基线）不可直接改；确需变更先向用户确认，再 `unfreeze <name> --reason "..."`，并同步受影响文档与阶段；
- 人工门（S1/S2/S3/S4/S8）必须由用户确认后才能 `approve ... --by user`，不得替用户宣称已确认；
- 敏感改动（隐私/记忆写入/评分规则/prompt 等，见 `{{STATE_DIR}}/gate_policy.yaml`）逐次向用户确认。

## 文档同步是完成条件

- 改需求/契约/行为时，按 `{{STATE_DIR}}/workflow.md` 的“文档同步映射”同步对应权威文档；文档没同步，任务不算完成；
- 窗口被迫中断、来不及同步时，立即执行 `python scripts/workflow_gate.py pending-add "待同步内容"` 留痕；下个窗口首屏会看到，清空前不能通过 S5；
- 不要只改代码就宣称完成；汇报时说明：口径变化 / 测试结果 / 同步了哪些文档与进度 / 遗留项。

## 审核与子代理

- S7 审核必须独立只读：只输出 `reviews/` 报告，不改源码/契约/数据；阻塞项回 S5 修复后基于新 diff 复审；
- S7 审核前硬门：先执行 `python scripts/workflow_gate.py bug-recall --paths "..." --module "..." --keywords "..."`；审核报告须含「复用缺陷模式核查」章节并对召回记录逐条给结论；
- 审核发现用 `finding-add` / `finding-set` 登记流转，P0/P1 未全部 `verified`/`accepted_risk` 不能通过 S7；
- 换 Agent / 无等价 Hook 时降级为：每次阶段操作与写入前手动运行 `python scripts/workflow_gate.py status`，需要询问用户时直接暂停，靠 `approve`/`advance` 等 CLI 门禁兜底；
- 子代理只用于只读审核、并行测试用例生成、固定样本回归，不把全流程机械拆成串行子代理；
- 测试门（S6）：自动化测试必过；E2E 按改动范围触发（端到端主流程/UI 交互改动时必跑），不要求每次小改动跑全量 E2E。
