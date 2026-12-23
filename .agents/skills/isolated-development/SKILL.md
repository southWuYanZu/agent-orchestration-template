---
name: isolated-development
description: 隔离开发与自测，在方案冻结后实现需求或按失败回执修复时使用。
---

# 隔离开发与自测

编排中遵循仓库根目录 `agents/developer.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 输入

- 三份冻结文档路径与哈希校验结果
- 上一阶段 architect 的 PASS 回执
- `rules/integrations.json` 的实施槽配置（若 `enforceOnDevelopment: true`，`advance.py` 自动申请）

## 操作步骤

1. 先执行 `python3 scripts/draft_and_freeze.py check -r <requestId>`。
2. 核对实施槽（`python3 scripts/integrations.py slot acquire <requestId>`）和 `git worktree list`，从指定基线创建或复用 `worktrees/<requestId>/` 专属分支。
3. 按方案实施，先跑受影响测试再跑回归，记录命令、退出码和提交 SHA；修复回执须写明「改了什么、为何这次能过」。
4. 仅在授权范围内推送和创建 PR，描述含 requestId + 三份 hash。

## 检查清单

- 在独立 worktree（`worktrees/<requestId>/`）实现
- 自测并保留测试输出证据（命令 + 退出码）
- 提交 Conventional Commits 的 PR，描述含 requestId + 三份 hash

## 最小命令序列

```bash
python3 scripts/draft_and_freeze.py check -r <requestId>
python3 scripts/integrations.py slot acquire <requestId>
python3 scripts/advance.py input <requestId> --stage DEVELOPMENT
python3 scripts/advance.py advance <requestId> --stage DEVELOPMENT --dri developer --result PASS \
  --files "worktrees/<requestId>/..." --test "pytest -> N passed" --risk "无风险" \
  --next "PM 并行分派 reviewer+qa" --evidence <evidenceId>
```

## 输出样例

```text
测试结果: python -m pytest -> 6 passed, exit=0, commit=634877a
修改文件: worktrees/REQ-001/slot.py
风险: 超时释放需 QA 黑盒复核
下一步: PM 并行分派 reviewer 与 qa
```

## 完成判据（Done when）

- `check -r <requestId>` 仍 PASS，冻结文档零改动
- PR 已开且描述含 requestId 与三份 hash
- 自测命令、退出码、evidenceId 齐全，五字段回执通过 `scripts/advance.py`
