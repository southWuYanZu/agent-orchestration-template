---
name: isolated-development
description: 隔离开发与自测，在方案冻结后实现需求或按失败回执修复时使用。
---

# 隔离开发与自测

编排中遵循仓库根目录 `agents/developer.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 操作步骤

先执行 python3 scripts/draft_and_freeze.py check -r <requestId>。核对实施槽和 git worktree list，从指定基线创建或复用该需求专属分支。按方案实施，先跑受影响测试再跑回归，记录命令、退出码和提交 SHA。仅在授权范围内推送和创建 PR。

## 检查清单

- 在独立 worktree（worktrees/<requestId>/）实现
- 自测并保留测试输出证据
- 提交 Conventional Commits 的 PR，描述含 requestId + 三份 hash
