---
id: BUG-000
title: <一句话缺陷模式名>
status: active
version: 1
created_at: YYYY-MM-DD
updated_at: YYYY-MM-DD
defect_type: <类别，如 idempotency / contract-drift / boundary / security>
modules:
  - <代码路径或模块名>
applies_when:
  keywords:
    - <召回关键词>
  paths:
    - <相关源码路径>
  symptoms:
    - <可观察症状>
superseded_by: ""
---

<!-- 新记录先放 docs/bugs/candidates/BUG-CAND-xx.md（status: candidate），
     经 `python scripts/workflow_gate.py bug-approve BUG-CAND-xx --by user` 批准后进入 entries/。 -->

## 缺陷模式

<这类缺陷的通用形态（不绑定具体某次 bug 的行号）。>

## 触发条件（applies_when）

<什么改动/模块/场景下最容易再次出现；与 frontmatter applies_when 对应。>

## 根本原因

<机理层面的原因，不是"代码写错了"。>

## 修复模式 / 防范措施

<可复用的修复套路与预防手段（检查点、约束、类型设计、测试断言）。>

## 证据与不适用边界

- 证据：`<文件:行号 / 测试路径 / 命令输出>`
- 不适用：<哪些场景不该套用这条记录>

## 关联测试 / 回归用例

- `<测试文件>::<用例名>`

## 版本记录

| 版本 | 日期 | 变更 |
| --- | --- | --- |
| 1 | YYYY-MM-DD | 初始入库 |
