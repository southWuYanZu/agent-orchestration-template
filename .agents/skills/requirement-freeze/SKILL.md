---
name: requirement-freeze
description: 分阶段冻结需求，在人类确认需求与验收标准后、架构方案交付后或核验冻结文件时使用。
---

# 分阶段冻结需求

从仓库根目录执行。先核对 requestId 和当前阶段，保留人类确认记录。

## 输入

- 人类确认的目标、边界与验收标准
- `rules/integrations.json` 的审批模式（默认 local）

## 操作步骤

1. 需求和验收均明确获批后，由 PM 先用 `scripts/integrations.py approval issue <requestId> inputs --approver "human:owner" --approval-evidence <evidenceId>` 取得签名凭证，再执行 `python3 scripts/draft_and_freeze.py freeze-inputs -r <requestId> --approver "human:owner" --approval-evidence <evidenceId> --approval-token "<token>"`（缺 acceptance.md 时自动从 candidate 生成）。保存两份摘要，交给架构师。
2. 架构阶段用 `python3 scripts/draft_and_freeze.py check-inputs -r <requestId>` 核对两份输入。收到架构师 PASS 回执后原样保存 plan.md。
3. 由 PM 签发 plan 审批凭证后运行 `python3 scripts/draft_and_freeze.py freeze-plan -r <requestId> --approver "human:owner" --approval-evidence <evidenceId> --approval-token "<token>"` 追加方案摘要，再运行 `python3 scripts/draft_and_freeze.py check -r <requestId>` 核对三份文件。
4. 任一步失败停止交接，报告失败文件及输出。阶段推进统一用 `scripts/advance.py`，每轮推进前跑 `scripts/receipt.py verify <requestId>`。禁止用 init 覆盖冻结记录。变更冻结内容须另开需求。

## 最小命令序列

```bash
python3 scripts/integrations.py approval issue <requestId> inputs --approver "human:owner" --approval-evidence <requestId>-E-FREEZE
python3 scripts/draft_and_freeze.py freeze-inputs -r <requestId> --approver "human:owner" --approval-evidence <requestId>-E-FREEZE --approval-token "<token>"
python3 scripts/draft_and_freeze.py check-inputs -r <requestId>
python3 scripts/draft_and_freeze.py freeze-plan -r <requestId> --approver "human:owner" --approval-evidence <requestId>-E-PLAN --approval-token "<token>"
python3 scripts/draft_and_freeze.py check -r <requestId>
python3 scripts/receipt.py verify <requestId>
```

## 输出样例

```text
[FREEZE-INPUTS] REQ-002 frozen at 2026-12-23T12:00:00+08:00
  requirement.md: sha256:...
  acceptance.md: sha256:...
```

## 完成判据（Done when）

- `hashes.inputs.json` 与 `hashes.json` 均已落盘，三份文档哈希在文档、state 两处一致
- `check-inputs` 与 `check` 退出码为 0
- 人工确认记录（审批人、时间、决定、证据 ID、签名 token）写入 `approvalRecords` 与事件日志
