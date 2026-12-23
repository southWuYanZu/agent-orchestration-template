---
name: release-check
description: 发布检查，在合并后准备预发布、投产检查或回滚时使用。
---

# 发布检查

编排中遵循仓库根目录 `agents/ops.md` 的输入、权限和交接合同。单独调用只执行用户指定范围，不推进状态。

## 输入

- Gatekeeper PASS 回执、合并后的分支与制品版本
- `rules/integrations.json` 的 deploy 模式（`local` / `jenkins`）与 approval 模式（`local` / `feishu`）

## 操作步骤

1. 核对合并记录、制品版本、目标环境及回滚版本；从 Conventional Commits 生成 release note。
2. 按 `deploy.mode` 检查环境：local 仅输出本地检查结论；jenkins 配齐凭据后执行 `deploy check` 连通性校验并按实际 Job 预发布，记录部署 ID。
3. 预发后记录健康检查结果，核实审批对应同一版本和环境；缺系统连接、授权或审批时返回 BLOCKED，禁止模拟部署成功。
4. 投产 go/no-go 与不可逆操作必须走人类审批；投产失败按总章程回滚一次并保留证据。

## 检查清单

- 从合并后的 Conventional Commits 生成 release note
- 核对目标环境配置、版本号、依赖
- 通过 Jenkins 预发布到测试环境，记录部署 ID（外部模式就绪时）
- 检查人类审批记录后才允许投产；数据库迁移/密钥/权限变更单独审批

## 最小命令序列

```bash
python3 scripts/integrations.py deploy
python3 scripts/integrations.py approval verify <requestId> --approver "human:owner" --evidence <id> --token "<token>"
python3 scripts/advance.py input <requestId> --stage DEPLOY
```

## 输出样例

```text
结论: BLOCKED
测试结果: rules/integrations.json deploy.mode=local，无真实部署系统 / evidence: REQ-002-E-DEP
下一步: 配置 jenkins 凭据后再执行预发布
```

## 完成判据（Done when）

- release note、目标环境/版本、回滚版本与部署 ID（或明确 BLOCKED 原因）均留痕
- 预发健康检查结果已记录；无人类审批不得标记投产
- 回执五字段 + 唯一 `evidenceId` 通过 `scripts/advance.py` 校验
