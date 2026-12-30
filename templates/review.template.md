---
stage: S7
iteration: 1
base_commit: ""
diff_manifest: ""
reviewer: 独立只读审核
confidence: high
round: 1
supersedes: ""
verdict: PASS_WITH_GAPS
open_blockers: 0
reviewed_at: YYYY-MM-DD
---

# 独立审核报告 — S7 / Iteration 1 / Round 1

> 审核窗口只读：不得修改源码、契约、配置、数据库或生产数据；只写 reviews/ 报告（Hook 限制审核子代理仅可写 reviews/；未识别标识时由主窗口落盘）。
> 裁决：`PASS`（无阻塞） / `PASS WITH GAPS`（仅剩非阻塞 P2，open_blockers=0） / `FAIL`（有 P0/P1 阻塞，回 S5 修复后基于新 diff 复审）。
> 发现状态（与 `reviews/findings.yaml` 一致）：`open` → `fixed` → `verified`；或 `accepted_risk`（需用户确认）/ `rejected`。

## 1. 审核范围与基线

- 变更范围（文件/commit/`diff_manifest`）：
- 对照的权威文档：PRD `版本/状态`、契约 `版本/状态`、UI 基线 `版本/状态`、S4 规格、progress、test-report
- 审核方式：对照 spec/验收标准逐条判定（不接收执行者的自评结论）

## 2. 验收标准逐条判定

| 需求/AC | 判定（满足/部分/不满足/未验证） | 证据（代码位置/测试/命令输出） | 缺口编号 |
| --- | --- | --- | --- |
| AC-001-1 |  |  |  |
|  |  |  |  |

## 3. 契约与文档同步核对

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| API/事件契约与实现一致 |  |  |
| 数据模型/状态机与实现一致 |  |  |
| 权威文档已同步（需求/契约/计划进度） |  |  |
| 已冻结文件未被绕过修改 |  |  |

## 4. 复用缺陷模式核查

> 先运行 `python scripts/workflow_gate.py bug-recall --paths "..." --module "..." --keywords "..."`，把输出的召回表粘贴到本节；每条召回记录必须给出审核结论（已核查结果 / 不适用+理由）。`review-add` 会校验本节与召回记录。

- 召回时间 / 查询：

| ID | 标题 | 触发条件 | 关联测试 | 审核结论 |
| --- | --- | --- | --- | --- |
|  |  |  |  |  |

## 5. 问题清单（每条需在 reviews/findings.yaml 登记）

### P0（阻塞，必须修复）
- [ ] P0-01 …（状态: open）

### P1（阻塞，必须修复）
- [ ] P1-01 …（状态: open）

### P2（非阻塞，可后续）
- [ ] P2-01 …（状态: open）

> 登记命令：`finding-add <RV-id> --level P0|P1|P2 --title "..." --evidence "..."`；
> 关闭/复核：`finding-set <finding-id> --status fixed|verified|accepted_risk|rejected --evidence "..."`（`accepted_risk` 需 `--by user`）。

## 6. 阻塞项关闭表（复审时更新）

| 编号 | 问题 | 修复提交/diff | 关闭状态（open/fixed/verified/accepted_risk/rejected） | 复审证据 |
| --- | --- | --- | --- | --- |
|  |  |  |  |  |

## 7. 未验证项

- 未验证内容及原因（无法本地验证/需真机/需人工验收）：

## 8. 结论与置信度

- 裁决：PASS / PASS WITH GAPS / FAIL
- 未关闭阻塞项数量：0
- 置信度：high / medium / low（说明依据或扣分原因）
- 是否允许进入 S8 人工验收：是/否
