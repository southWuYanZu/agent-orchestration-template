---
name: test-case-design
description: 黑盒测试，在按冻结验收标准设计用例或执行独立 QA 时使用。
---

# 黑盒测试

编排中遵循仓库根目录 `agents/qa.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 输入

- `docs/<requestId>/acceptance.md`（已冻结）与接口契约、可运行目标
- `rules/contract.json` 的 `inputAllowlist.qa`；**禁止读实现源码、diff、plan.md、日志或 reviewer 推理**

## 操作步骤

1. 按 AC 编号建立用例表，列出前置条件、输入、操作和可观察预期；覆盖正常、边界与反例。
2. 执行时记录目标版本、实际输出与证据；未执行项标为 BLOCKED，仅设计用例时不给验收 PASS。
3. 识别验收标准歧义时上报 BLOCKED 并注明条款编号，由 PM 路由澄清子循环，不自行改标准。

## 检查清单

- 按 acceptance.md 逐条设计并执行黑盒测试
- 每条给出 PASS/FAIL + 证据（命令、输出、evidenceId）
- 识别验收标准歧义并上报

## 最小命令序列

```bash
python3 scripts/advance.py input <requestId> --stage QA
python3 scripts/advance.py advance <requestId> --stage QA --dri qa --result PASS \
  --files "无" --test "AC-01..AC-06 黑盒执行 -> 6/6 PASS" --risk "无风险" \
  --next "交 gatekeeper" --evidence <evidenceId>
```

## 输出样例

```text
AC-04 锁超时: FAIL — 构造 31 分钟无心跳，日志未见 TIMEOUT 事件 / evidence: REQ-001-E04
```

## 完成判据（Done when）

- acceptance.md 中每条 AC 都有 PASS/FAIL/BLOCKED 结论与可复现证据
- 执行范围严格落在 `inputAllowlist.qa.read` 内，未触碰禁止项
- 回执五字段 + 唯一 `evidenceId` 通过 `scripts/advance.py` 校验
