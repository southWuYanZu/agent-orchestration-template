---
name: code-review
description: 白盒评审，在独立检查需求 PR 的 diff 与架构方案时使用。
---

# 白盒评审

编排中遵循仓库根目录 `agents/code-reviewer.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 输入

- `docs/<requestId>/plan.md`、PR diff 与提交 SHA
- developer 的 PASS 自测回执
- `rules/contract.json` 的 `inputAllowlist.code-reviewer`；**禁止读 QA 结论或回执**

## 操作步骤

1. 锁定被审提交 SHA，按 `scripts/advance.py input <requestId> --stage REVIEW` 获取允许输入。
2. 逐项对照计划和变更；对每个问题说明触发输入、实际后果和定位依据（文件 + 行号）。
3. 缺少必要上下文时列出缺失项并返回 BLOCKED，不得猜测；不做风格挑剔。

## 检查清单

- diff 与 plan.md / 架构约束的一致性
- 边界条件、错误处理、并发、安全问题
- 给出 PASS / FAIL / BLOCKED 与具体问题清单（文件 + 行号 + 原因）

## 最小命令序列

```bash
python3 scripts/advance.py input <requestId> --stage REVIEW
git diff <base>..<head>
python3 scripts/advance.py advance <requestId> --stage REVIEW --dri code-reviewer --result PASS \
  --files "无" --test "diff <base>..<head> 对照 plan.md -> PASS" --risk "无风险" \
  --next "等待 QA 与 gatekeeper" --evidence <evidenceId>
```

## 输出样例

```text
结论: FAIL
测试结果: worktrees/REQ-001/slot.py:42 未在超时分支写 TIMEOUT 事件 / evidence: REQ-001-E-R1
风险: AC-04 无法被 QA 观察到
下一步: 回 developer 修复超时 sweep
```

## 完成判据（Done when）

- 问题清单每条含文件 + 行号 + 触发输入 + 实际后果，或明确 PASS 依据
- 未读取 `orchestration/logs/*.jsonl`、QA 结论或快照
- 回执五字段 + 唯一 `evidenceId` 通过 `scripts/advance.py` 校验
