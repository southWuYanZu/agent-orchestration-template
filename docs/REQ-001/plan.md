# 实现方案 · REQ-001（冻结 v1）

## 任务拆解
1. orchestration/state.json 新增 implementSlot 字段。
2. scripts/slot.py 实现 acquire / release / heartbeat / timeout sweep 四个命令。
3. PM 调度词中增加：分配前先 acquire，失败则 QUEUED。
4. 日志记录每次锁事件到 orchestration/logs/<requestId>.jsonl。

## 改动点
- scripts/slot.py（新增）
- orchestration/state.json（结构变更）
- PM 启动词（流程约束）

## 接口契约
- acquire(requestId) -> PASS | FAIL | BLOCKED
- release(requestId) -> PASS | FAIL
- heartbeat(requestId) -> PASS | FAIL
- sweep(timeoutMinutes) -> 自动释放并记录 TIMEOUT

## 数据影响
- 仅本地 state.json 与日志；不碰业务数据库。

## 测试策略
- QA 黑盒按 acceptance.md 的 AC-01 ~ AC-06 逐条执行。
- 不读实现源码。

## 回滚方案
- 恢复上一版 state.json；删除 slot.py；日志保留。

## 评级
- 风险：常规
- 难度：常规
