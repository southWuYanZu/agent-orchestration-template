---
name: architecture-design
description: 设计实施方案，在需求与验收冻结后制定 plan.md 或评估澄清方案可行性时使用。
---

# 设计实施方案

编排中遵循仓库根目录 `agents/architect.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 输入

- `docs/<requestId>/requirement.md` 与 `acceptance.md`（已冻结）
- `rules/contract.json`、项目架构约束

## 操作步骤

1. 核对冻结输入摘要，按 AC 编号列出实现任务、依赖顺序与验证方法。
2. 为接口写明请求、返回值和错误行为，标注迁移风险及回滚触发条件。
3. 澄清模式只返回可行性意见，不改任何冻结文档。

## 检查清单

- `plan.md`：任务拆解、改动点、接口契约、数据影响、测试策略、回滚方案
- 风险评级（常规/复杂/高风险/不可逆）与难度评级（机械/常规/复杂）
- 指出冻结文档中的矛盾或不可实现之处

## 最小命令序列

```bash
python3 scripts/draft_and_freeze.py check-inputs -r <requestId>
python3 scripts/advance.py input <requestId> --stage ARCHITECTURE
python3 scripts/receipt.py verify <requestId>
```

## 输出样例

```markdown
## AC-04 锁超时
- 任务：新增 timeout sweep，按 lastHeartbeat 判定 30 分钟超时
- 验证：构造过期心跳，断言日志出现 TIMEOUT 事件
- 风险评级：常规；难度：常规
```

## 完成判据（Done when）

- `plan.md` 逐条覆盖全部 AC 编号，含接口契约、测试策略、风险/难度评级与回滚方案
- 未修改 `requirement.md`、`acceptance.md`、`hashes.inputs.json`（`check-inputs` 仍 PASS）
- 回执五字段 + 唯一 `evidenceId` 通过 `scripts/advance.py` 校验
