---
name: quality-gate
description: 合并门禁，在核对同一提交的评审和验收回执并判定合并条件时使用。
---

# 合并门禁

编排中遵循仓库根目录 `agents/gatekeeper.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 输入

- `docs/<requestId>/hashes.json`、`orchestration/state.<requestId>.json`、`orchestration/logs/<requestId>.jsonl`
- reviewer 与 QA 的 PASS 回执、PR commit 标题与正文
- `rules/integrations.json` 的审批模式

## 操作步骤

确认两份回执对应同一 requestId 和版本，证据缺失则 BLOCKED。由 PM 代跑以下写状态命令，传入真实结论和提交标题，门禁角色只读审计输出。

`python3 scripts/draft_and_freeze.py gate -r "$requestId" --review "$review" --qa "$qa" --commit "$subject" --commit-body "$body"`

退出码为零且结果为 PASS 才通过。执行错误按 BLOCKED 处理。记录输出，不自动合并。脚本审计的真实回执、人工确认、冻结哈希、状态与预算均须通过。

## 检查清单

- 审计硬规则：review=PASS、QA=PASS、三份 hash 一致、commit 规范并绑定 requestId/hash、人工确认、状态 ACTIVE、预算未超限、无未审批不可逆操作
- 输出可复现的 PASS/FAIL/BLOCKED 与失败项清单

## 最小命令序列

```bash
python3 scripts/receipt.py verify "$requestId"
python3 scripts/draft_and_freeze.py gate -r "$requestId" --review PASS --qa PASS \
  --commit "feat: ... $requestId" --commit-body "$body"
```

## 输出样例

```text
[GATE] REQ-002 reviewReceipt: PASS
[GATE] REQ-002 RESULT: PASS (REQ-002-GATE-1a2b3c4d) -> 允许合并
```

## 完成判据（Done when）

- `gate` 退出码为 0 且输出 `RESULT: PASS`，各项检查全部 PASS
- gatekeeper PASS 回执带唯一 `evidenceId` 写入事件日志
- `scripts/receipt.py verify <requestId>` 仍 PASS；未执行合并
