# 验收标准 · REQ-001（冻结 v1）

> 每条格式：给定前置条件/输入 → 预期可观察行为。QA 仅依据本文件做黑盒验收。

## AC-01 单实施槽互斥
给定实施槽空闲时 REQ-A 申请锁 → 申请成功，state.json 中 implementSlot.owner = REQ-A 且 locked = true。

## AC-02 并发冲突拒绝
给定 REQ-A 已持锁且未释放时 REQ-B 申请锁 → 申请被拒绝，REQ-B 状态进入 QUEUED，不产生任何文件写入。

## AC-03 释放后可再分配
给定 REQ-A 释放锁 → implementSlot.locked = false；随后 REQ-B 申请 → 成功，owner = REQ-B。

## AC-04 锁超时
给定锁持有者超过 30 分钟未心跳且未释放 → 系统自动释放锁，并记录一条 TIMEOUT 事件到日志。

## AC-05 边界：重复申请
给定 REQ-A 已持锁时 REQ-A 再次申请 → 返回 BLOCKED 并提示「已持有锁」，不得重复加锁。

## AC-06 反例：无 requestId
给定申请不带 requestId → 拒绝，返回 FAIL，不修改任何状态。

## 禁止
- 不接受「性能更好」「体验更顺滑」类不可测描述作为通过依据。
- 任何标准变更必须新建版本并重新冻结，不得原地修改。
