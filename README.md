# Demo 总览 · 多 Agent 研发编排

这是一个**可查看、可本地运行**的最小示例，演示第 6 版编排设计如何落成文件与脚本。

## 我每天怎么用（最短回答）

1. 用 Cursor 打开本目录，Agent 模式开一个会话，**只贴一次** `PM启动词.md`。
2. 此后每次发布需求：复制 `新需求发布模板.md` 填空，直接贴进这个会话（或写「新需求 REQ-002：……」）。
3. PM 会创建 `docs/REQ-002/`，调需求分析师产出草稿，**停下来找你确认**。
4. 你说「确认冻结」→ PM 跑 `python scripts/draft_and_freeze.py init -r REQ-002` 冻结 hash。
5. 然后 PM 自己调度 architect / developer / 并行 reviewer+qa / gate / ops；只在投产前和不可逆操作处再找你。
6. 想看进度：让它报告状态；或直接看 `orchestration/state.REQ-002.json` 和日志。

> 需求发到「PM 会话」，事实落在「`docs/<requestId>/` + `orchestration/state.<requestId>.json` + 日志」。

## 自动闭环优先（重要原则）

人只定目的和红线；分解、实现、验证、路由、修复、归档由系统自己完成。只有 4 类判断回到人：需求确认、验收冻结、投产 go/no-go、不可逆操作审批。

- PM 拥有**流程路由裁判权**：失败分类、退回目标、重试/澄清决策、HALTED 预授权解除，均自主完成。
- QA/analyst 报歧义 → 默认进**澄清子循环**（analyst 修订候选标准 → architect 检查 → QA 重验，上限 2 轮），不直接找人；已冻结文档不得在子循环中修改。
- HALTED 可由项目记忆中的**预授权自动解除**（失败类型 + 恢复路径 + 最大轮数 + 预算上限），无授权才通知人。
- 详见 `责任链与重试规范.md` 与 `docs/memory/project/PROJECT.md` 的预授权段落。

## 群聊类比

| 群聊 | 本 Demo |
|---|---|
| 群 | 当前 Cursor 会话（主 Agent = PM） |
| @成员 | `Task` 工具调用 `.cursor/agents/` 下的角色卡 |
| 群公告 | 冻结的 requirement / acceptance / plan + hashes.json |
| 群消息格式 | 5 字段回执（结论/修改文件/测试结果/风险/下一步）+ evidenceId |
| 聊天记录 | `orchestration/logs/<requestId>.jsonl` |
| 当前进度 | `orchestration/state.<requestId>.json`（含 DRI、attempts、loopGuard、chain） |
| 群规总章程 | `责任链与重试规范.md` |
| 管理员按钮 | Gatekeeper 脚本 + 飞书审批（示例里用命令行代替） |

## 需求规范记忆怎么留存（重要）

这是「第二次开发时知道前面做了什么、需求是什么、完成度是什么」的机制，**全部落盘在 git 仓库里，不依赖聊天记录或 AI 记忆**：

| 记忆层 | 文件 | 记录什么 | 谁更新 |
|---|---|---|---|
| 需求总登记表 | `docs/registry.json` | 每个 requestId 的标题、目标、状态、完成度、产物路径、事件历史（只增不删） | PM 每阶段 |
| 需求级档案 | `docs/<requestId>/` + `orchestration/logs/<requestId>.jsonl` | 需求/验收/方案原文、hash、每一步回执与证据 | PM + 各 DRI |
| 阶段快照 | `docs/snapshots/<requestId>/<时间>.json` | 某时刻的完成度、阶段、DRI、回执链、预算消耗 | `progress.py snapshot` |
| 项目长期记忆 | `docs/memory/project/PROJECT.md` | 从 0 到 1 做过什么、关键决策、用户偏好、未完成项 | 需求收尾时 PM 提炼 |
| 经验层 | `docs/memory/experience/LESSONS.md` | 失败模式、防呆对策、阈值校准 | HALTED/收尾时回流 |

**第二次开发时怎么看**：新会话贴一次 `PM启动词.md`，PM 会先读取 registry + 两层记忆 + 经验层，启动问候直接报告「所有需求的状态/完成度、项目做过什么、踩过哪些坑」。也可以自己随时跑：

```powershell
python scripts/progress.py list              # 所有需求：状态 + 完成度
python scripts/progress.py show REQ-001      # 某需求完整摘要（目标、阶段、DRI、历史、证据）
python scripts/progress.py snapshot REQ-001  # 生成一份当前快照存档
```

设计要点：聊天记录只用于会话回溯；**规范记忆必须文件化 + git 化**，这样任何新会话、新成员、新项目 clone 后都拿到同一份“前面做了什么”。

## 文件地图

```
agent-orchestration-demo/
├── .cursor/agents/            # 7 个角色卡（PM 由主会话担任）
│   ├── requirements-analyst.md
│   ├── architect.md
│   ├── developer.md
│   ├── code-reviewer.md
│   ├── qa.md
│   ├── gatekeeper.md
│   └── ops.md
├── 责任链与重试规范.md         # 总章程：DRI矩阵/交接合同/重试回路/防死循环
├── PM启动词.md                # v3：新需求接单 + BROKEN_CHAIN 自检 + 反循环 + 记忆读写
├── 新需求发布模板.md           # 复制填空即发布
├── docs/
│   ├── registry.json          # 需求总登记表（状态/完成度/历史）
│   ├── REQ-001/               # 示例需求（冻结文档 + hash）
│   ├── snapshots/REQ-001/     # 阶段快照
│   └── memory/
│       ├── project/PROJECT.md      # 项目长期记忆
│       └── experience/LESSONS.md   # 经验层
├── orchestration/
│   ├── state.json             # 默认模板（REQ-001 使用）
│   └── logs/REQ-001.jsonl     # 全链路回执日志
├── scripts/
│   ├── draft_and_freeze.py    # init/check/gate，支持 -r <requestId>
│   ├── progress.py            # 需求记忆汇总：list/show/snapshot/register
│   └── hash_and_gate.py       # 旧版（写死 REQ-001），保留作参考
└── worktrees/                 # 开发者隔离工作区占位
```

## 试跑命令（不需要 Cursor 也能看效果）

在本目录打开终端：

```powershell
python scripts/draft_and_freeze.py check -r REQ-001
python scripts/draft_and_freeze.py gate -r REQ-001 --review PASS --qa PASS --commit "feat(slot): add single implementation slot"
```

失败路径（正确拒绝放行）：

```powershell
python scripts/draft_and_freeze.py gate -r REQ-001 --review FAIL --qa PASS --commit "feat(slot): add single implementation slot"
```

新建需求的冻结动作（PM 在人类确认后执行）：

```powershell
python scripts/draft_and_freeze.py init -r REQ-002
```

## 责任链与防失控要点

- **责任唯一**：每阶段一个 DRI；PM 永远不是 DRI。
- **交接不断链**：每轮必须带上一阶段 PASS 回执 + evidenceId；BROKEN_CHAIN 自检。
- **独立验证**：reviewer 白盒、QA 黑盒，并行、上下文隔离，QA 禁止读源码。
- **规则化合并**：Gatekeeper 是确定性脚本，不接受「风险低放行」。
- **反死循环**：三级计数 + 失败签名检测 + 乒乓检测 + HALTED；超限只允许人类解除。
- **可追溯**：回执含 DRI/attempt/证据 ID；人工审批依据完整日志。

## 说明

- demo 的业务需求（单实施槽）只是承载机制的示例；Jenkins / 飞书是角色卡里的提示词描述，未接真实系统。
- 当前是「单会话 PM 编排」：只在 Cursor 会话中推进，不会自己定时醒来；7×24 需要外部调度器（Windows 任务计划 + `cursor-agent` CLI 或 CI 定时触发）。
