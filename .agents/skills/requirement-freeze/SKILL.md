---
name: requirement-freeze
description: 分阶段冻结需求，在人类确认需求与验收标准后、架构方案交付后或核验冻结文件时使用。
---

# 分阶段冻结需求

从仓库根目录执行。先核对 requestId 和当前阶段，保留人类确认记录。

1. 需求和验收均明确获批后，由 PM 先用 `scripts/integrations.py approval issue <requestId> inputs --approver "human:owner" --approval-evidence <evidenceId>` 取得签名凭证，再执行 `python3 scripts/draft_and_freeze.py freeze-inputs -r <requestId> --approver "human:owner" --approval-evidence <evidenceId> --approval-token "<token>"`（缺 acceptance.md 时自动从 candidate 生成）。保存两份摘要，交给架构师。
2. 架构阶段用 `python3 scripts/draft_and_freeze.py check-inputs -r <requestId>` 核对两份输入。收到架构师 PASS 回执后原样保存 plan.md。
3. 由 PM 签发 plan 审批凭证后运行 `python3 scripts/draft_and_freeze.py freeze-plan -r <requestId> --approver "human:owner" --approval-evidence <evidenceId> --approval-token "<token>"` 追加方案摘要，再运行 `python3 scripts/draft_and_freeze.py check -r <requestId>` 核对三份文件。
4. 任一步失败停止交接，报告失败文件及输出。阶段推进统一用 `scripts/advance.py`，每轮推进前跑 `scripts/receipt.py verify <requestId>`。禁止用 init 覆盖冻结记录。变更冻结内容须另开需求。
