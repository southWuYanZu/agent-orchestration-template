---
name: requirement-analysis
description: 分析新需求，在收到业务描述或澄清候选条款时使用。
---

# 分析新需求

编排中遵循仓库根目录 `agents/requirements-analyst.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 输入

- 原始需求描述（由 PM 转述，不脑补）
- `rules/contract.json` 的五字段回执契约

## 操作步骤

1. 区分事实、假设和缺口；将目标映射到条款，检查遗漏与冲突。
2. 为每条验收标准分配 AC 编号，写明「给定输入/前置条件 → 预期可观察行为」，覆盖正常、边界与反例。
3. 澄清模式只返回候选差异及受影响 AC 编号，不修改已冻结文档。

## 检查清单

- `requirement.md`：背景/目标/非目标/范围/风险/依赖
- `acceptance.candidate.md`：每条含 AC 编号、可观察预期、边界或反例，标注 CANDIDATE
- 列出信息缺口与待澄清问题；缺口未解决时返回 BLOCKED

## 最小命令序列

```bash
python3 scripts/advance.py input <requestId> --stage REQUIREMENT_ANALYSIS
python3 scripts/receipt.py verify <requestId>
```

## 输出样例

```markdown
## AC-01 单实施槽互斥
给定实施槽空闲时 REQ-A 申请锁 → 申请成功，implementSlot.owner = REQ-A 且 locked = true。
```

## 完成判据（Done when）

- 两份草稿文件落盘且 `acceptance.candidate.md` 含 CANDIDATE 标记
- 每条 AC 可观察、可判 PASS/FAIL，不含「体验更好」类不可测描述
- 回执五字段 + 唯一 `evidenceId` 齐全，由 `scripts/advance.py` 校验通过
