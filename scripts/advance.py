#!/usr/bin/env python3
"""统一推进命令：接收回执 → 校验契约 → 写日志 → 派生 state/chain → 同步 registry → 生成快照。

设计原则：orchestration/logs/<id>.jsonl 是唯一事实来源；state 与 registry 是其确定性投影。
每次推进都重新校验五字段、DRI、evidenceId、反循环与重试上限，任一不满足直接拒绝。

Usage:
  python scripts/advance.py REQ-002 --stage DEVELOPMENT --dri developer --result PASS \\
      --files "worktrees/REQ-002/impl.py" --test "pytest -> 4 passed" \\
      --risk "无风险" --next "PM 并行分派 reviewer+qa" --evidence REQ-002-E03
  python scripts/advance.py sync REQ-001

No third-party dependencies.
"""
import argparse
import json
import sys
from typing import Optional
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import draft_and_freeze as df  # noqa: E402
import receipt as rc  # noqa: E402
import integrations as ig  # noqa: E402
import switches as sw  # noqa: E402

ROOT = df.ROOT
DOCS = df.DOCS
ORCH = df.ORCH
CONTRACT = ROOT / "rules" / "contract.json"
REGISTRY = DOCS / "registry.json"
TZ = timezone(timedelta(hours=8))


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def contract() -> dict:
    return df.load_json(CONTRACT, {})


def stage_index(stage: str, c: dict) -> int:
    aliases = c.get("stageAliases", {})
    s = aliases.get(stage, stage)
    stages = c.get("stages", [])
    return stages.index(s) if s in stages else -1


def atomic_write(path: Path, data) -> None:
    df.save_json(path, data)


def derive_state(request_id: str, c: dict, previous: dict, new_entry: Optional[dict] = None) -> dict:
    """从日志与上一版 state 派生新 state；不直接接受外部传入的 counts/hashes。"""
    entries = df.log_entries(request_id)
    stage = new_entry["stage"] if new_entry else previous.get("stage", "REQUIREMENT_SUBMIT")
    dri = c.get("driByStage", {}).get(stage, previous.get("dri"))
    conclusion = new_entry["receipt"].get("结论") if new_entry else None
    status = previous.get("status", "ACTIVE")
    halt_reason = previous.get("haltReason")

    # 从日志派生 attempts / failures / loopGuard
    attempts = {}
    failures = {}
    prev_sig = None
    repeat = 0
    for e in entries:
        st = e.get("stage")
        attempts[st] = attempts.get(st, 0) + 1
        r = rc.normalize_receipt(e.get("receipt"))
        if r.get("结论") == "FAIL":
            key = c.get("stageToLimitKey", {}).get(st)
            if key:
                failures[key] = failures.get(key, 0) + 1
            sig = rc.failure_signature(e)
            if sig:
                repeat = repeat + 1 if sig == prev_sig else 0
                prev_sig = sig
        else:
            prev_sig = None
            repeat = 0

    # 死循环或超限 → 自动 HALTED
    limits = c.get("retryLimits", {})
    limit_hit = [k for k, v in failures.items() if v > limits.get(k, 5)]
    if repeat >= 1 or limit_hit:
        status = "HALTED"
        halt_reason = f"LOOP_GUARD:repeat={repeat},limits={limit_hit}" if limit_hit else "LOOP_GUARD:repeatSignature=2"
        dri = "human:project-owner"

    chain = [
        {
            "stage": e.get("stage"),
            "dri": e.get("dri"),
            "receipt": rc.normalize_receipt(e.get("receipt")).get("结论"),
            "evidenceId": e.get("evidenceId"),
            "at": e.get("ts"),
        }
        for e in entries
    ]

    state = dict(previous)
    state.update({
        "requestId": request_id,
        "stage": stage,
        "dri": dri,
        "status": status,
        "haltReason": halt_reason,
        "chain": chain if chain else previous.get("chain", []),
        "attempts": attempts,
        "failures": failures,
        "loopGuard": {"lastFailureSignature": prev_sig, "repeatCount": repeat, "pingPongCount": previous.get("loopGuard", {}).get("pingPongCount", 0)},
        "updatedAt": now(),
    })
    # 仅当收到新 PASS 回执且非人工挂起时，推进到下一阶段
    if new_entry and conclusion == "PASS" and status == "ACTIVE":
        idx = stage_index(stage, c)
        stages = c.get("stages", [])
        # 下一个阶段是「完成该阶段后」的状态；从第 4 个真实回执之后视为下一阶段执行中
        if idx >= 0 and idx + 1 < len(stages):
            nxt = stages[idx + 1]
            state["stage"] = nxt
            state["dri"] = c.get("driByStage", {}).get(nxt, dri)
    return state


def sync_registry(request_id: str, state: dict, c: dict) -> None:
    reg = df.load_json(REGISTRY, {"version": 1, "requests": []})
    entries = reg.setdefault("requests", [])
    item = next((r for r in entries if r.get("requestId") == request_id), None)
    if item is None:
        item = {
            "requestId": request_id,
            "title": state.get("goal", request_id),
            "goal": state.get("goal", ""),
            "createdAt": now(),
            "owner": "human:project-owner",
            "artifacts": {},
            "history": [],
        }
        entries.append(item)
    idx = stage_index(state.get("stage", ""), c)
    total = len(c.get("stages", [])) - 1
    logs = df.log_entries(request_id)
    history = list(item.get("history", []))
    for e in logs:
        eid = e.get("evidenceId")
        if eid and not any(h.get("evidenceId") == eid for h in history):
            history.append({
                "at": e.get("ts"),
                "event": f"{e.get('stage')} {rc.normalize_receipt(e.get('receipt')).get('结论')}",
                "by": e.get("actor"),
                "evidenceId": eid,
            })
    item.update({
        "status": state.get("status", "ACTIVE"),
        "stage": state.get("stage", "REQUIREMENT_SUBMIT"),
        "dri": state.get("dri", ""),
        "progress": f"{idx}/{total}",
        "progressPercent": round(idx / total * 100) if total else 0,
        "updatedAt": now(),
        "artifacts": {
            **item.get("artifacts", {}),
            "state": str(df.state_path(request_id).relative_to(ROOT)).replace("\\", "/"),
            "log": str(df.log_path(request_id).relative_to(ROOT)).replace("\\", "/"),
        },
        "history": history,
    })
    reg["updatedAt"] = now()
    atomic_write(REGISTRY, reg)


def snapshot(request_id: str) -> Path:
    s = rc.build_summary(request_id) if hasattr(rc, "build_summary") else None
    if s is None:
        import progress
        s = progress.build_summary(request_id)
    path = DOCS / "snapshots" / request_id / f"{now().replace(':', '-')}.json"
    atomic_write(path, s)
    return path


def cmd_advance(args) -> int:
    c = contract()
    rid = args.request
    sp = df.ensure_state(rid)
    previous = df.load_json(sp, {})
    entries = df.log_entries(rid)
    seen = {e.get("evidenceId") for e in entries}
    if args.evidence in seen:
        print(f"[ADVANCE] FAIL evidenceId 重复: {args.evidence}")
        return 1
    stage = c.get("stageAliases", {}).get(args.stage, args.stage)
    if stage not in c.get("stages", []):
        print(f"[ADVANCE] FAIL 未知阶段: {args.stage}")
        return 1
    sw_ok, sw_msg = sw.check_stage(stage)
    if not sw_ok:
        print(f"[ADVANCE] BLOCKED 开关未启用: {sw_msg}；用 `python3 scripts/switches.py set --profile ...` 开启")
        return 2
    expected = c.get("driByStage", {}).get(stage)
    if expected != args.dri:
        print(f"[ADVANCE] FAIL 阶段 {stage} 的 DRI 应为 {expected}, 收到 {args.dri}")
        return 1
    if args.result == "PASS" and args.next == "无":
        print("[ADVANCE] FAIL PASS 回执不得写下一步=无")
        return 1
    if args.result in ("FAIL", "BLOCKED") and not args.why:
        print("[ADVANCE] FAIL 失败回执必须写 --why（改了什么、为何这次能过）")
        return 1
    receipt = {
        "结论": args.result,
        "修改文件": args.files,
        "测试结果": args.test,
        "风险": args.risk,
        "下一步": args.next,
    }
    errors = df.validate_receipt(receipt)
    if errors:
        print("[ADVANCE] FAIL:", "; ".join(errors))
        return 1
    entry = {
        "ts": now(),
        "actor": args.dri,
        "stage": stage,
        "dri": args.dri,
        "attempt": sum(1 for e in entries if e.get("stage") == stage) + 1,
        "receipt": receipt,
        "evidenceId": args.evidence,
    }
    if args.why:
        entry["retryJustification"] = args.why
    sig = rc.failure_signature(entry)
    prior = [rc.failure_signature(e) for e in entries]
    if sig and len(prior) >= 2 and prior[-1] == sig == prior[-2]:
        print("[ADVANCE] FAIL 连续 2 次相同失败签名，触发 HALTED，不允许重试")
        return 1
    key = c.get("stageToLimitKey", {}).get(stage)
    if key and args.result == "FAIL":
        fails = sum(1 for e in entries if e.get("stage") == stage
                    and rc.normalize_receipt(e.get("receipt")).get("结论") == "FAIL")
        if fails + 1 > c.get("retryLimits", {}).get(key, 5):
            print(f"[ADVANCE] FAIL 阶段 {stage} 超过重试上限")
            return 1
    if previous.get("status") == "HALTED":
        print("[ADVANCE] FAIL 状态为 HALTED，禁止自动推进；需命中预授权或人工解除")
        return 1
    if stage == "DEVELOPMENT" and args.result == "PASS" and ig.cfg_section("slot").get("enforceOnDevelopment", False):
        slot = ig.slot_run("acquire", rid)
        if slot["status"] != "PASS":
            print(f"[ADVANCE] BLOCKED 实施槽不可用: {slot.get('reason')}")
            return 2
        entry["slotEvidence"] = slot.get("slot", {})

    df.append_log(rid, entry)
    state = derive_state(rid, c, previous, entry)
    atomic_write(sp, state)
    sync_registry(rid, state, c)
    snap = snapshot(rid)
    print(f"[ADVANCE] {rid} {stage} {args.result} ({args.evidence}) -> {state['stage']} / {state['dri']} [{state['status']}]")
    print(f"[ADVANCE] snapshot: {snap.relative_to(ROOT)}")
    if state["status"] == "HALTED":
        print(f"[ADVANCE] HALTED: {state['haltReason']}")
        return 2
    return 0


def cmd_sync(args) -> int:
    c = contract()
    rid = args.request
    sp = df.state_path(rid)
    if not sp.exists():
        print(f"[SYNC] FAIL state missing: {sp.relative_to(ROOT)}")
        return 1
    errors = rc.check_consistency(rid, ignore_derived=True)
    if errors:
        print("[SYNC] FAIL 一致性校验不通过:", "; ".join(errors))
        return 1
    previous = df.load_json(sp, {})
    state = derive_state(rid, c, previous, None)
    entries = df.log_entries(rid)
    if entries:
        last_stage = c.get("stageAliases", {}).get(entries[-1].get("stage"), entries[-1].get("stage"))
        # 最后一个真实阶段的 PASS 回执表示「该阶段已完成」，state 指向下一阶段
        idx = stage_index(last_stage, c)
        stages = c.get("stages", [])
        next_stage = stages[idx + 1] if 0 <= idx < len(stages) - 1 and rc.normalize_receipt(entries[-1].get("receipt")).get("结论") == "PASS" else last_stage
        if next_stage in stages:
            state["stage"] = next_stage
            state["dri"] = c.get("driByStage", {}).get(next_stage, state.get("dri"))
    # 仅同步由日志派生的字段，保留 state 中手工填写的 goal/approvals/budget 等
    keep = {"goal", "approvals", "approvalRecords", "budget", "escalation", "implementSlot", "hashes", "gate"}
    for k in keep:
        if k in previous:
            state[k] = previous[k]
    atomic_write(sp, state)
    sync_registry(rid, state, c)
    print(f"[SYNC] {rid} state 与 registry 已对齐: {state['stage']} / {state['dri']} [{state['status']}]")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    adv = sub.add_parser("advance", help="校验并推进一个阶段（日志 -> state -> registry -> 快照）")
    adv.add_argument("request")
    adv.add_argument("--stage", required=True)
    adv.add_argument("--dri", required=True)
    adv.add_argument("--result", required=True, choices=["PASS", "FAIL", "BLOCKED"])
    adv.add_argument("--files", required=True)
    adv.add_argument("--test", required=True)
    adv.add_argument("--risk", required=True)
    adv.add_argument("--next", required=True)
    adv.add_argument("--evidence", required=True)
    adv.add_argument("--why", help="FAIL/BLOCKED 的重试理由")
    syn = sub.add_parser("sync", help="按日志重新派生 state 与 registry")
    syn.add_argument("request")
    inp = sub.add_parser("input", help="输出某阶段/角色的允许输入清单（调度隔离）")
    inp.add_argument("request")
    inp.add_argument("--stage", required=True)
    inp.add_argument("--dri", help="角色名，默认由契约按阶段推导")
    args = parser.parse_args()
    if args.cmd == "input":
        c = contract()
        st = c.get("stageAliases", {}).get(args.stage, args.stage)
        dri = args.dri or c.get("driByStage", {}).get(st, "")
        allow = c.get("inputAllowlist", {}).get(dri)
        if not allow:
            print(f"[INPUT] FAIL 契约未定义 {dri} 的输入白名单")
            return 1
        out = {"requestId": args.request, "stage": st, "dri": dri,
               "read": [p.replace("<requestId>", args.request) for p in allow["read"]],
               "forbid": allow["forbid"]}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    return cmd_advance(args) if args.cmd == "advance" else cmd_sync(args)


if __name__ == "__main__":
    sys.exit(main())
