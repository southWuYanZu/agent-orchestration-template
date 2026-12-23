# 多 Agent 研发编排模板

这个仓库提供一套可落盘、可校验、可恢复的多 Agent 研发编排骨架。角色职责、可复用流程、跨阶段规则和项目记忆分别存放，方便迁移到不同的客户端和项目。

## 架构边界

- `AGENTS.md` 是仓库级入口，说明阅读顺序、阶段约束和常用命令。
- `agents/` 保存角色合同。每个角色文件描述职责、输入、输出、禁止事项和交接要求。
- `.agents/skills/` 保存可复用的阶段流程，例如需求分析、架构设计、隔离开发、代码评审、测试设计和质量门禁。
- `rules/` 保存跨角色通用规则和机器可读契约：`rules/chain-and-retry.md`（总章程）、`rules/contract.json`（阶段/DRI/回执/重试/输入白名单/隔离的单一可执行来源）、`rules/preauthorizations.json`（预授权唯一来源）、`rules/integrations.json`（本地/外部系统开关）。
- `templates/` 保存新需求模板。
- `.cursor/agents/` 是兼容入口，指向根目录的角色合同。
- `docs/` 保存需求档案、验收标准、执行计划、索引和项目记忆。
- `orchestration/` 保存状态快照和事件日志。
- `scripts/` 提供冻结、校验、门禁、回执校验与统一推进命令。
- `worktrees/` 用于隔离开发工作树。

`PM启动词.md` 只负责启动 PM 编排。旧的中文规则文件保留为跳转说明，新需求统一使用英文目录中的规范文件。

## 日常流程

1. PM 按任务分段读取 `AGENTS.md`、角色合同、责任链规则、项目记忆和目标需求。
2. 需求分析师产出 `requirement.md` 与 `acceptance.md` 草稿。
3. 人类确认需求输入后，冻结需求和验收文档。
4. 架构师基于冻结输入产出 `plan.md`。
5. 人类确认方案后，冻结执行计划。
6. 开发、评审、测试、门禁和运维按责任链推进，每个阶段写入回执和证据。

## 冻结与校验

新需求推荐按以下顺序执行（本地模式默认无需外部凭据；外部模式见 `rules/integrations.json`）。

```bash
python3 scripts/integrations.py approval issue REQ-002 inputs --approver "human:project-owner" --approval-evidence REQ-002-E-FREEZE
python3 scripts/draft_and_freeze.py freeze-inputs -r REQ-002 --approver "human:project-owner" --approval-evidence REQ-002-E-FREEZE --approval-token "<上一步 token>"
python3 scripts/draft_and_freeze.py check-inputs -r REQ-002
python3 scripts/draft_and_freeze.py freeze-plan -r REQ-002 --approver "human:project-owner" --approval-evidence REQ-002-E-PLAN --approval-token "<plan token>"
python3 scripts/draft_and_freeze.py check -r REQ-002
python3 scripts/draft_and_freeze.py gate -r REQ-002 --review PASS --qa PASS --commit "feat: ... REQ-002"
python3 scripts/receipt.py verify REQ-002
```

`freeze-inputs` 在缺少 `acceptance.md` 时从 `acceptance.candidate.md` 生成并冻结两份输入 hash，必须带 `--approver` 与 `--approval-evidence`（人工确认凭证）。`freeze-plan` 在输入哈希仍然一致时冻结执行计划，并生成最终哈希记录。`check` 校验档案和哈希。`gate` 从 `orchestration/logs/<id>.jsonl` 读取真实 reviewer/QA PASS 回执、校验审批与预算后才判定放行。`scripts/receipt.py` 提供五字段回执追加、反循环/重试上限校验和跨文件一致性自检；`scripts/advance.py` 把「回执校验 → 写日志 → 派生 state/chain → 同步 registry → 生成快照」合并为一个命令。

脚本也保留 `init` 命令，用于兼容仓库中已有的早期需求档案。

## 集成开关（G3/G4）

`rules/integrations.json` 三组开关，默认全部 `local`，无需外部账号：

| 组 | `local` | 配成外部模式 |
|---|---|---|
| `slot.mode` | `flock` + CAS 文件锁，`30` 分钟超时、TIMEOUT 日志；`enforceOnDevelopment: true` 时 `advance.py` 在开发阶段自动申请实施槽 | `sqlite`（内置 CAS 表）或 `postgres`（需 `ORCH_PG_DSN`）；`scripts/integrations.py slot acquire/heartbeat/release/sweep` |
| `approval.mode` | HMAC 签名凭证，`approval issue` 签发、`freeze-*` 校验，拒绝自报或伪造 token | `feishu`：填 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`approvalCode`，`approval issue/verify` 走真实飞书审批实例 |
| `deploy.mode` | 本地检查，生产仍须人类审批 | `jenkins`：填 `JENKINS_URL`、`JENKINS_USER`、`JENKINS_API_TOKEN`、`jobName`，`deploy check` 连通性校验 |

外部模式缺配置/凭据时一律 `BLOCKED`（退出码 2），**绝不静默降级为本地**。角色输入白名单见 `rules/contract.json` 的 `inputAllowlist`，由 `scripts/advance.py input <requestId> --stage <stage>` 输出，PM 在调度子 Agent 时透传。

## 多 Agent 开关与阶段交接

`rules/switches.json` 定义 profile（默认 `full`），本地覆盖写入 `rules/switches.local.json`（不入库），由 `scripts/switches.py` 管理并在 `advance.py` / `freeze-plan` 中强制校验：

```bash
python3 scripts/switches.py show
python3 scripts/switches.py set --profile requirements   # 只启用 pm + requirements-analyst，止于 FREEZE
python3 scripts/switches.py check REQ-002 --stage DEVELOPMENT  # 未启用则 BLOCKED(2)
python3 scripts/switches.py export REQ-002 --out handoff/REQ-002.json --bundle handoff/
# 另一人/另一台机器接手：
python3 scripts/switches.py import handoff/REQ-002.json --bundle handoff/ --register
python3 scripts/switches.py verify-import REQ-002
python3 scripts/switches.py set --profile development
```

交接包内含阶段产物、逐项哈希与原始终止回执，导入时逐项校验，防止口头交接丢失证据。

## 新项目引入（一键 bootstrap）

```bash
python3 scripts/bootstrap.py /path/to/new-project --dry-run
python3 scripts/bootstrap.py /path/to/new-project
```

只复制编排骨架（规则/契约/角色/技能/脚本/模板/测试），清理演示需求并初始化空白 registry，不碰目标项目业务代码。之后改 `docs/memory/project/PROJECT.md` 与 `rules/integrations.json`，把 `agents/pm.md` 贴进主会话即可启动。

## 回归测试

在不污染真实数据的前提下运行脚本级回归：

```bash
python3 tests/test_scripts.py    # 冻结/审批凭证/回执/门禁/推进 主链路
python3 tests/test_recovery.py   # 多需求并发、HALTED 防循环、跨会话从日志重建
```

## 记忆与恢复

- `docs/registry.json` 保存需求索引和项目记忆入口。
- `docs/<REQ-ID>/` 保存需求、验收、计划和哈希文件。
- `orchestration/state.<REQ-ID>.json` 保存当前编排状态（仅 REQ-001 可回退到 `state.json`）。
- `orchestration/logs/` 保存阶段事件和交接记录。

新会话按需提取目标需求的状态和相关条款，再从最后一个已确认阶段继续。任意哈希不一致都要停止交接。失败只能在责任链规定的边界重试，超过上限需要升级。

## 质量约束

- 需求未确认时不能冻结验收输入。
- 方案未冻结时不能进入实现阶段。
- QA 只读取验收标准、测试数据和验证结果。
- reviewer 独立审查实现，不以 QA 结论替代代码审查。
- 门禁必须通过脚本，脚本失败时不能合并。
- 所有阶段回执遵循 `rules/contract.json` 与 `schemas/receipt.schema.json` 的五字段契约，带 `evidenceId`，由 `scripts/advance.py` 校验落盘。
