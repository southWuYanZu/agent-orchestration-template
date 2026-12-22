# 新需求发布模板

> 用法：复制本文件，把 `{{ }}` 里的占位符填掉，然后粘贴到 PM 会话。
> PM 会据此创建 `docs/{{REQUEST_ID}}/`、`orchestration/logs/{{REQUEST_ID}}.jsonl`、`state.{{REQUEST_ID}}.json`，并走责任链。

---

【新需求 {{REQUEST_ID}}】

一句话目标：{{用一句话说明要解决什么}}

背景/为什么：{{1-2 句}}

范围（必须做的事）：
- {{...}}
- {{...}}

非目标（明确不做的事）：
- {{...}}

约束/红线（不可违反）：
- {{如：不能修改的模块、性能预算、兼容性要求}}

已知依赖/风险：{{没有就写「无」}}

我希望的验收方式：{{可测的行为描述，或写「由 PM + 需求分析师推导候选验收标准」}}

是否需要人类确认点之外额外审批：{{是/否，若是写明}}

---

## PM 收到后必须执行

1. 检查 `docs/{{REQUEST_ID}}/` 是否已存在；若不存在，创建目录。
2. 调用 requirements-analyst 产出：
   - `docs/{{REQUEST_ID}}/requirement.md`
   - `docs/{{REQUEST_ID}}/acceptance.candidate.md`（标注 CANDIDATE）
3. **停下来等人类确认**目标、边界、候选验收标准（人工介入点 1+2）。
4. 人类确认后运行：
   `python3 scripts/draft_and_freeze.py freeze-inputs -r {{REQUEST_ID}}`
   （自动把 candidate 复制成 acceptance.md 并冻结两份输入 hash，创建 `state.{{REQUEST_ID}}.json`）
5. 按责任链继续：architect → PM 执行 freeze-plan 和 check → developer → 并行 reviewer+qa → gate → ops → 人工投产审批。
6. 所有回执写入 `orchestration/logs/{{REQUEST_ID}}.jsonl`，状态写入 `state.{{REQUEST_ID}}.json`。
