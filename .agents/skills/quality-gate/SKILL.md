---
name: quality-gate
description: 合并门禁，在核对同一提交的评审和验收回执并判定合并条件时使用。
---

# 合并门禁

编排中遵循仓库根目录 `agents/gatekeeper.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 操作步骤

确认两份回执对应同一 requestId 和版本，证据缺失则 BLOCKED。由 PM 代跑以下写状态命令，传入真实结论和提交标题，门禁角色只读审计输出。

`python3 scripts/draft_and_freeze.py gate -r "$requestId" --review "$review" --qa "$qa" --commit "$subject" --commit-body "$body"`

退出码为零且结果为 PASS 才通过。执行错误按 BLOCKED 处理。记录输出，不自动合并。

## 检查清单

- 审计五项硬规则：review=PASS、QA=PASS、三份 hash 一致、commit 规范、无未审批不可逆操作
- 输出可复现的 PASS/FAIL/BLOCKED 与失败项清单
