#!/usr/bin/env python3
"""回执校验与责任链一致性校验（单一事实来源：orchestration/logs/<id>.jsonl）。

Usage:
  python scripts/receipt.py validate REQ-001
  python scripts/receipt.py append REQ-001 --stage QA --dri qa --result PASS \
      --files "无" --test "pytest -> 6 passed" --risk "无风险" --next "交 gatekeeper" \
      --evidence REQ-001-E10
  python scripts/verify.py REQ-001
  python scripts/verify.py --all

No third-party dependencies.
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import draft_and_freeze as df  # noqa: E402

ROOT = df.ROOT
DOCS = df.DOCS
ORCH = df.ORCH
REGISTRY = DOCS / "registry.json"
CONTRACT = ROOT / "rules" / "contract.json"


def _contract() -> dict:
    return df.load_json(CONTRACT, {})


STAGES = _contract().get("stages", [])
DRI_BY_STAGE = {**_contract().get("driByStage", {}), "PLAN_FREEZE": "human"}
LIMITS = _contract().get("retryLimits", {})
STAGE_TO_LIMIT_KEY = _contract().get("stageToLimitKey", {})
ALIASES = _contract().get("stageAliases", {})
TZ = timezone(timedelta(hours=8))


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def load_json(path: Path, default=None):
    return df.load_json(path, default)


def normalize_receipt(receipt) -> dict:
    """兼容旧日志中字符串形式的 修改文件；其余五字段须为非空字符串。"""
    if not isinstance(receipt, dict):
        return {}
    r = dict(receipt)
    if isinstance(r.get("修改文件"), list):
        r["修改文件"] = ", ".join(str(x) for x in r["修改文件"]) or "无"
    return r


def validate_entry(entry: dict, seen_ids: set) -> list:
    errors = []
    for field in ("ts", "actor", "stage", "dri", "attempt", "receipt", "evidenceId"):
        if field not in entry:
            errors.append(f"missing log field: {field}")
    eid = entry.get("evidenceId")
    if not eid or not isinstance(eid, str):
        errors.append("missing evidenceId")
    elif eid in seen_ids:
        errors.append(f"duplicate evidenceId: {eid}")
    else:
        seen_ids.add(eid)
    receipt = normalize_receipt(entry.get("receipt"))
    conclusion = receipt.get("结论")
    if conclusion == "APPROVED" and entry.get("dri") == "human":
        # 人类确认记录允许 APPROVED 结论（字段仍是五字段）
        for f in df.RECEIPT_FIELDS:
            if not isinstance(receipt.get(f), str) or not receipt[f].strip():
                errors.append(f"missing/empty approval field: {f}")
    else:
        errors.extend(df.validate_receipt(receipt))
    stage = entry.get("stage")
    dri = entry.get("dri")
    if stage in DRI_BY_STAGE and dri != DRI_BY_STAGE[stage]:
        errors.append(f"stage {stage} DRI should be {DRI_BY_STAGE[stage]}, got {dri}")
    if conclusion == "PASS" and receipt.get("下一步") == "无":
        errors.append("PASS receipt cannot say 下一步=无")
    return errors


def failure_signature(entry: dict) -> str:
    receipt = normalize_receipt(entry.get("receipt"))
    if receipt.get("结论") != "FAIL":
        return ""
    reason = receipt.get("测试结果", "")
    files = receipt.get("修改文件", "")
    return hashlib.sha256((reason + "+" + files).encode("utf-8")).hexdigest()[:16]


def cmd_validate(args) -> int:
    request_id = args.request
    entries = df.log_entries(request_id)
    if not entries:
        print(f"[RECEIPT] {request_id} 无日志")
        return 1
    seen_ids = set()
    errors = []
    signatures = []
    for i, entry in enumerate(entries, 1):
        errs = validate_entry(entry, seen_ids)
        for e in errs:
            errors.append(f"entry#{i} ({entry.get('evidenceId', '?')}): {e}")
        sig = failure_signature(entry)
        if sig:
            signatures.append((i, sig, entry.get("stage"), entry.get("evidenceId")))
    repeats = 0
    for j in range(1, len(signatures)):
        if signatures[j][1] == signatures[j - 1][1]:
            repeats += 1
            if repeats >= 2:
                errors.append(f"死循环：连续 2 次相同失败签名 {signatures[j][1]}")
                break
        else:
            repeats = 0
    # 阶段重试上限
    counts = {}
    for entry in entries:
        stage = entry.get("stage")
        key = STAGE_TO_LIMIT_KEY.get(stage)
        if key and normalize_receipt(entry.get("receipt")).get("结论") == "FAIL":
            counts[key] = counts.get(key, 0) + 1
            if counts[key] > LIMITS[key]:
                errors.append(f"阶段 {stage} FAIL 次数 {counts[key]} 超过上限 {LIMITS[key]}")
    if errors:
        for e in errors:
            print("[RECEIPT] FAIL:", e)
        return 1
    print(f"[RECEIPT] {request_id}: PASS ({len(entries)} 条回执，五字段与 evidenceId 齐全，无循环/超限)")
    return 0


FIVE_FIELDS = ("结论", "修改文件", "测试结果", "风险", "下一步")


def cmd_append(args) -> int:
    request_id = args.request
    entries = df.log_entries(request_id)
    seen_ids = {e.get("evidenceId") for e in entries}
    if args.evidence in seen_ids:
        print(f"[APPEND] FAIL evidenceId 重复: {args.evidence}")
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
        print("[APPEND] FAIL:", "; ".join(errors))
        return 1
    if args.result == "PASS" and args.next == "无":
        print("[APPEND] FAIL PASS 回执不得写下一步=无")
        return 1
    if args.result == "FAIL" and not args.why:
        print("[APPEND] FAIL FAIL 回执必须写 --why（改了什么、为何这次能过），否则不允许重试")
        return 1
    entry = {
        "ts": now(),
        "actor": args.dri,
        "stage": args.stage,
        "dri": args.dri,
        "attempt": sum(1 for e in entries if e.get("stage") == args.stage) + 1,
        "receipt": receipt,
        "evidenceId": args.evidence,
    }
    if args.why:
        entry["retryJustification"] = args.why
    errors = validate_entry(entry, set())
    if errors:
        print("[APPEND] FAIL:", "; ".join(errors))
        return 1
    sig = failure_signature(entry)
    prior = [failure_signature(e) for e in entries]
    if sig and len(prior) >= 2 and prior[-1] == sig == prior[-2]:
        print("[APPEND] FAIL 连续 2 次相同失败签名，触发 HALTED，不允许重试")
        return 1
    key = STAGE_TO_LIMIT_KEY.get(args.stage)
    if key and args.result == "FAIL":
        fails = sum(1 for e in entries if e.get("stage") == args.stage
                    and normalize_receipt(e.get("receipt")).get("结论") == "FAIL")
        if fails + 1 > LIMITS[key]:
            print(f"[APPEND] FAIL 阶段 {args.stage} 超过重试上限 {LIMITS[key]}")
            return 1
    df.append_log(request_id, entry)
    print(f"[APPEND] {request_id} {args.stage} {args.result} ({args.evidence})")
    return 0


def check_consistency(request_id: str, ignore_derived: bool = False) -> list:
    errors = []
    d = df.req_dir(request_id)
    sp = df.state_path(request_id)
    _, _, hash_errors = df.verify_hashes(request_id)
    errors.extend(hash_errors)
    if not sp.exists():
        errors.append(f"state missing: {sp.relative_to(ROOT)}")
        return errors
    state = load_json(sp, {})
    entries = df.log_entries(request_id)
    seen_ids = set()
    for i, entry in enumerate(entries, 1):
        for e in validate_entry(entry, seen_ids):
            errors.append(f"log#{i}: {e}")
    chain = state.get("chain", [])
    if chain and len(chain) > len(entries):
        errors.append(f"state.chain ({len(chain)}) 多于日志 ({len(entries)})")
    log_ids = {e.get("evidenceId") for e in entries}
    for i, c in enumerate(chain, 1):
        if c.get("evidenceId") not in log_ids:
            errors.append(f"state.chain#{i} evidenceId 不在日志中: {c.get('evidenceId')}")
        if c.get("stage") == "GATE" and c.get("receipt") != "PASS":
            errors.append(f"state.chain#{i} GATE 回执非 PASS")
    reg = load_json(REGISTRY, {}).get("requests", [])
    found = next((r for r in reg if r.get("requestId") == request_id), None)
    if not found:
        errors.append(f"registry.json 缺少 {request_id}")
    elif not ignore_derived:
        if found.get("stage") != state.get("stage"):
            errors.append(f"registry.stage={found.get('stage')} != state.stage={state.get('stage')}")
        if found.get("status") != state.get("status"):
            errors.append(f"registry.status={found.get('status')} != state.status={state.get('status')}")
        artifacts = found.get("artifacts", {})
        expected_state = str(sp.relative_to(ROOT)).replace("\\", "/")
        if artifacts.get("state") and artifacts["state"] != expected_state:
            errors.append(f"registry.artifacts.state={artifacts['state']} != {expected_state}")
    if (d / "hashes.inputs.json").exists() and state.get("status") == "ACTIVE":
        inputs = load_json(d / "hashes.inputs.json", {}).get("hashes", {})
        frozen = load_json(d / "hashes.json", {}).get("hashes", {})
        for name, h in inputs.items():
            if frozen and frozen.get(name) != h:
                errors.append(f"{name} 冻结输入与最终哈希冲突")
    preauth = load_json(ROOT / "rules" / "preauthorizations.json", {}).get("preAuthorizations")
    if preauth is None:
        errors.append("rules/preauthorizations.json 缺少 preAuthorizations")
    if "preAuthorizations" in state:
        errors.append("state.json 仍内嵌 preAuthorizations，应只保留 rules/preauthorizations.json")
    project_text = (DOCS / "memory" / "project" / "PROJECT.md").read_text(encoding="utf-8")
    if "rules/preauthorizations.json" not in project_text:
        errors.append("PROJECT.md 未指向 rules/preauthorizations.json 单一来源")
    if "maxExtraRounds" in project_text:
        errors.append("PROJECT.md 仍内嵌预授权明细，应统一由 rules/preauthorizations.json 维护")
    c = _contract()
    skills = c.get("skills", {})
    for name, rel in skills.items():
        spath = ROOT / rel
        if not spath.exists():
            errors.append(f"skill {name} 缺失: {rel}")
            continue
        text = spath.read_text(encoding="utf-8")
        for marker in ("## 输入", "## 最小命令序列", "## 输出样例", "## 完成判据（Done when）"):
            if marker not in text:
                errors.append(f"skill {name} 缺少 {marker}")
    for stage, key in c.get("stageSkills", {}).items():
        if key not in skills:
            errors.append(f"stage {stage} 指向未登记 skill: {key}")
    return errors


def cmd_verify(args) -> int:
    request_ids = []
    if args.all:
        request_ids = [r["requestId"] for r in load_json(REGISTRY, {}).get("requests", [])]
    else:
        request_ids = [args.request]
    bad = 0
    for rid in request_ids:
        errors = check_consistency(rid)
        if errors:
            bad += 1
            print(f"[VERIFY] {rid}: FAIL")
            for e in errors:
                print("  -", e)
        else:
            print(f"[VERIFY] {rid}: PASS")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    val = sub.add_parser("validate", help="校验某需求的回执链")
    val.add_argument("request")
    app = sub.add_parser("append", help="追加五字段回执到事件日志")
    app.add_argument("request")
    app.add_argument("--stage", required=True)
    app.add_argument("--dri", required=True)
    app.add_argument("--result", required=True, choices=["PASS", "FAIL", "BLOCKED"])
    app.add_argument("--files", required=True)
    app.add_argument("--test", required=True)
    app.add_argument("--risk", required=True)
    app.add_argument("--next", required=True)
    app.add_argument("--evidence", required=True)
    app.add_argument("--why", help="FAIL/BLOCKED 重试理由：改了什么、为何这次能过")
    ver = sub.add_parser("verify", help="校验文档/哈希/日志/状态/登记表的一致性")
    ver.add_argument("request", nargs="?")
    ver.add_argument("--all", action="store_true", help="校验 registry 中全部需求")
    args = parser.parse_args()
    if args.cmd == "validate":
        return cmd_validate(args)
    if args.cmd == "append":
        return cmd_append(args)
    if args.cmd == "verify":
        if not args.all and not args.request:
            parser.error("verify 需要 request 或 --all")
        return cmd_verify(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
