# Project Agent Instructions

本仓库是多 Agent 研发编排模板。按 `agents/pm.md` 的启动规则分段读取相关内容，涉及的来源包括 `rules/chain-and-retry.md`、`docs/registry.json`、项目记忆和目标需求档案。

PM 负责流程路由和状态维护。角色职责放在 `agents/<role>.md`，可复用流程放在 `.agents/skills/<skill>/SKILL.md`。Cursor 使用 `.cursor/agents/` 作为兼容入口。

新需求先由需求分析师产出 requirement 和 acceptance 草稿。人类确认后冻结输入文档，再由架构师产出 plan。冻结方案后才能进入开发、评审、测试和门禁阶段。

推荐使用以下命令完成冻结和校验。

```bash
python3 scripts/integrations.py approval issue REQ-002 inputs --approver "human:project-owner" --approval-evidence REQ-002-E-FREEZE
python3 scripts/draft_and_freeze.py freeze-inputs -r REQ-002 --approver "human:project-owner" --approval-evidence REQ-002-E-FREEZE --approval-token "<token>"
python3 scripts/draft_and_freeze.py check-inputs -r REQ-002
python3 scripts/integrations.py approval issue REQ-002 plan --approver "human:project-owner" --approval-evidence REQ-002-E-PLAN
python3 scripts/draft_and_freeze.py freeze-plan -r REQ-002 --approver "human:project-owner" --approval-evidence REQ-002-E-PLAN --approval-token "<token>"
python3 scripts/draft_and_freeze.py check -r REQ-002
python3 scripts/receipt.py verify REQ-002
```

任何 hash 不一致都停止交接。QA 不读取实现源码，reviewer 不依赖 QA 结论。门禁必须通过脚本，脚本失败不得合并。

所有阶段回执使用仓库既有五字段格式，并写明 `evidenceId`。只在需求确认、验收冻结、投产 go/no-go 和不可逆操作时等待人类决定。
