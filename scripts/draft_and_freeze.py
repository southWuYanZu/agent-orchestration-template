#!/usr/bin/env python3
"""Draft-to-frozen workflow helper for the multi-agent orchestration template.

All commands take --request / -r (default: REQ-001).

Usage:
  python scripts/draft_and_freeze.py init   -r REQ-002 --approver "human:owner" --approval-evidence REQ-002-E-FREEZE
      Copy acceptance.candidate.md -> acceptance.md, then freeze hashes.
  python scripts/draft_and_freeze.py freeze-inputs -r REQ-002 --approver "human:owner" --approval-evidence REQ-002-E-FREEZE
      Copy candidate if needed, then freeze requirement.md and acceptance.md after human confirmation.
  python scripts/draft_and_freeze.py check-inputs -r REQ-002
      Verify the frozen input documents.
  python scripts/draft_and_freeze.py freeze-plan -r REQ-002 --approver "human:owner" --approval-evidence REQ-002-E-PLAN
      Verify inputs, then freeze requirement.md, acceptance.md and plan.md.
  python scripts/draft_and_freeze.py check -r REQ-002
      Verify frozen documents have not been modified.
  python scripts/draft_and_freeze.py gate -r REQ-002 \
      --review PASS --qa PASS --commit "feat(slot): add heartbeat REQ-002"
      Deterministic Gatekeeper rules backed by real receipts in the event log.

No third-party dependencies.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
ORCH = ROOT / "orchestration"
FILES = ("requirement.md", "acceptance.md", "plan.md")
INPUT_FILES = ("requirement.md", "acceptance.md")
CONVENTIONAL = re.compile(r"^(feat|fix|docs|refactor|test|chore|perf|build|ci|revert)(\(.+\))?!?: .+")
TZ = timezone(timedelta(hours=8))


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def req_dir(request_id: str) -> Path:
    safe = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", request_id or "")
    if not safe:
        raise SystemExit(f"[ERROR] invalid requestId: {request_id!r}")
    return DOCS / request_id


def sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def file_lock(path: Path):
    """Best-effort advisory lock so concurrent PM sessions do not corrupt state."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def save_json(path: Path, data) -> None:
    """Atomic write (temp file + fsync + replace) under an advisory lock."""
    with file_lock(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)


def _load_contract():
    c = load_json(ROOT / "rules" / "contract.json", {})
    return tuple(c.get("receiptFields", ["结论", "修改文件", "测试结果", "风险", "下一步"])), tuple(c.get("conclusions", ["PASS", "FAIL", "BLOCKED"]))


RECEIPT_FIELDS, CONCLUSIONS = _load_contract()


def state_path(request_id: str) -> Path:
    """每个 requestId 一个 state 文件；仅 REQ-001 可回退到模板 state.json。"""
    named = ORCH / f"state.{request_id}.json"
    if named.exists():
        return named
    if request_id == "REQ-001" and (ORCH / "state.json").exists():
        return ORCH / "state.json"
    return named


def log_path(request_id: str) -> Path:
    return ORCH / "logs" / f"{request_id}.jsonl"


def log_entries(request_id: str) -> list:
    p = log_path(request_id)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_log(request_id: str, entry: dict) -> None:
    with file_lock(log_path(request_id)):
        p = log_path(request_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())


def validate_receipt(receipt) -> list:
    """五字段回执校验；任何缺字段、空值或非法结论都视为 FAIL。"""
    errors = []
    if not isinstance(receipt, dict):
        return ["receipt is not an object"]
    for field in RECEIPT_FIELDS:
        if field not in receipt:
            errors.append(f"missing receipt field: {field}")
        elif not isinstance(receipt[field], str) or not receipt[field].strip():
            errors.append(f"empty receipt field: {field}")
    conclusion = receipt.get("结论")
    if conclusion is not None and conclusion not in CONCLUSIONS:
        errors.append(f"invalid conclusion: {conclusion!r}")
    if conclusion != "PASS" and receipt.get("下一步") not in (None, "无"):
        pass  # FAIL/BLOCKED 允许写明下一步，由 PM 路由
    return errors


def ensure_state(request_id: str) -> Path:
    path = state_path(request_id)
    if path.exists():
        return path
    state = {
        "requestId": request_id,
        "stage": "REQUIREMENT_DRAFT",
        "status": "ACTIVE",
        "dri": "requirements-analyst",
        "haltReason": None,
        "hashes": {},
        "implementSlot": {"owner": "none", "locked": False, "lastHeartbeat": None},
        "attempts": {},
        "failures": {"review": 0, "qa": 0},
        "loopGuard": {"lastFailureSignature": None, "repeatCount": 0, "pingPongCount": 0},
        "chain": [],
        "gate": {"review": "PENDING", "qa": "PENDING", "hashCheck": "PENDING", "commitCheck": "PENDING"},
        "approvals": {"requirement": "PENDING", "acceptance": "PENDING", "prod": "PENDING", "irreversibleOps": "NONE"},
        "approvalRecords": [],
        "budget": {"tokenLimit": 200000, "tokensUsed": 0, "iterationLimit": 5, "iterationsUsed": 0},
        "escalation": {"owner": "human:project-owner", "channel": "feishu", "lastEscalation": None},
    }
    target = ORCH / f"state.{request_id}.json"
    save_json(target, state)
    print(f"[INIT] created {target.relative_to(ROOT)}")
    return target


def require_approval(args, label: str, kind: str = "inputs") -> dict:
    """人工确认点必须有审批人、决定、证据引用与可验证凭证，否则拒绝冻结。"""
    approver = (getattr(args, "approver", None) or "").strip()
    evidence = (getattr(args, "approval_evidence", None) or "").strip()
    token = (getattr(args, "approval_token", None) or "").strip()
    missing = []
    if not approver:
        missing.append("--approver")
    if not evidence:
        missing.append("--approval-evidence")
    if not token:
        missing.append("--approval-token")
    if missing:
        raise SystemExit(f"[{label}] FAIL 缺少人类确认凭证: {', '.join(missing)}；"
                         "审批记录必须含审批人、时间、决定（APPROVED）与签名 token")
    import integrations
    res = integrations.approval_run("verify", args.request, kind, approver, evidence, token)
    if res["status"] != "PASS":
        raise SystemExit(f"[{label}] FAIL 人工确认凭证无效: {res.get('errors') or res.get('reason')}")
    return {"decision": "APPROVED", "approver": approver, "evidenceId": evidence,
            "approvalToken": token, "at": now()}


def record_approval(request_id: str, state: dict, kind: str, approval: dict,
                    stage: str, modified_files: list, receipt_text: str) -> None:
    """把人工确认落盘到 state.approvalRecords 和事件日志（五字段回执 + evidenceId）。"""
    existing = log_entries(request_id)
    if any(e.get("evidenceId") == approval["evidenceId"] for e in existing):
        raise SystemExit(f"[APPROVAL] FAIL evidenceId 重复: {approval['evidenceId']}")
    records = state.setdefault("approvalRecords", [])
    if any(r.get("kind") == kind for r in records):
        raise SystemExit(f"[APPROVAL] FAIL 已存在 {kind} 确认记录；冻结后不得重复确认或原地修改")
    records.append({"kind": kind, **approval})
    entry = {
        "ts": approval["at"],
        "actor": "human",
        "stage": stage,
        "dri": "human",
        "attempt": 1,
        "receipt": {
            "结论": "APPROVED",
            "修改文件": modified_files,
            "测试结果": receipt_text,
            "风险": "无风险",
            "下一步": "按责任链继续下一阶段",
        },
        "evidenceId": approval["evidenceId"],
    }
    append_log(request_id, entry)


def add_approval_args(p):
    p.add_argument("--approver", required=True, help="人类审批人标识，例如 human:project-owner")
    p.add_argument("--approval-evidence", required=True, help="人类确认的证据 ID（须唯一）")
    p.add_argument("--approval-token", required=True, help="由 scripts/integrations.py approval issue 签发的凭证")


def copy_candidate_if_needed(d: Path, request_id: str) -> bool:
    """模板要求 freeze-inputs 在缺少 acceptance.md 时从候选稿生成验收标准。"""
    if (d / "acceptance.md").exists():
        return False
    candidate = d / "acceptance.candidate.md"
    if not candidate.exists():
        return False
    text = candidate.read_text(encoding="utf-8").replace("CANDIDATE", "FROZEN")
    (d / "acceptance.md").write_text(text, encoding="utf-8")
    print(f"[FREEZE-INPUTS] {request_id} 由 acceptance.candidate.md 生成 acceptance.md")
    return True


def cmd_init(args) -> int:
    d = req_dir(args.request)
    approval = require_approval(args, "INIT", "plan")
    copy_candidate_if_needed(d, args.request)
    missing = [f for f in ("requirement.md", "acceptance.md", "plan.md") if not (d / f).exists()]
    if missing:
        print("[INIT] FAIL missing:", ", ".join(missing))
        return 1
    hashes = {name: sha256(d / name) for name in FILES}
    save_json(d / "hashes.json", {
        "requestId": args.request,
        "frozen": True,
        "frozenAt": approval["at"],
        "hashes": hashes,
    })
    sp = ensure_state(args.request)
    state = load_json(sp)
    record_approval(args.request, state, "inputs", approval, "FREEZE",
                    ["docs/" + args.request + "/acceptance.md", "docs/" + args.request + "/hashes.json"],
                    "freeze hashes -> " + ", ".join(f"{k}={v}" for k, v in hashes.items()))
    state.update({
        "stage": "FROZEN",
        "hashes": hashes,
        "approvals": {**state.get("approvals", {}), "requirement": "APPROVED", "acceptance": "APPROVED"},
    })
    save_json(sp, state)
    print(f"[INIT] {args.request} frozen at {approval['at']}")
    for k, v in hashes.items():
        print(f"  {k}: {v}")
    return 0


def cmd_freeze_inputs(args) -> int:
    d = req_dir(args.request)
    approval = require_approval(args, "FREEZE-INPUTS", "inputs")
    copied = copy_candidate_if_needed(d, args.request)
    missing = [name for name in INPUT_FILES if not (d / name).exists()]
    if missing:
        print("[FREEZE-INPUTS] FAIL missing:", ", ".join(missing))
        return 1
    hashes = {name: sha256(d / name) for name in INPUT_FILES}
    save_json(d / "hashes.inputs.json", {
        "requestId": args.request,
        "frozen": True,
        "frozenAt": approval["at"],
        "hashes": hashes,
    })
    sp = ensure_state(args.request)
    state = load_json(sp)
    files = (["docs/" + args.request + "/acceptance.md"] if copied else []) + [
        "docs/" + args.request + "/hashes.inputs.json"
    ]
    record_approval(args.request, state, "inputs", approval, "FREEZE", files,
                    "freeze-inputs hashes -> " + ", ".join(f"{k}={v}" for k, v in hashes.items()))
    state.update({
        "stage": "INPUTS_FROZEN",
        "hashes": {**state.get("hashes", {}), **hashes},
        "approvals": {**state.get("approvals", {}), "requirement": "APPROVED", "acceptance": "APPROVED"},
    })
    save_json(sp, state)
    print(f"[FREEZE-INPUTS] {args.request} frozen at {approval['at']}")
    for name, digest in hashes.items():
        print(f"  {name}: {digest}")
    return 0


def verify_input_hashes(request_id: str):
    d = req_dir(request_id)
    hash_file = d / "hashes.inputs.json"
    if not hash_file.exists():
        return [f"hashes.inputs.json missing for {request_id}"]
    frozen = load_json(hash_file, {}).get("hashes", {})
    sp = state_path(request_id)
    if not sp.exists():
        return [f"state missing for {request_id}"]
    state_hashes = load_json(sp, {}).get("hashes", {})
    errors = []
    for name in INPUT_FILES:
        if not (d / name).exists():
            errors.append(f"{name} missing")
            continue
        actual = sha256(d / name)
        ok = actual == frozen.get(name) == state_hashes.get(name)
        print(f"[CHECK-INPUTS] {request_id}/{name}: {'OK' if ok else 'MISMATCH'}  {actual}")
        if not ok:
            errors.append(f"{name} hash mismatch")
    return errors


def cmd_check_inputs(args) -> int:
    errors = verify_input_hashes(args.request)
    if errors:
        print("[CHECK-INPUTS] FAIL:", "; ".join(errors))
        return 1
    print(f"[CHECK-INPUTS] {args.request}: PASS")
    return 0


def cmd_freeze_plan(args) -> int:
    import switches as sw
    ok, msg = sw.check_stage("ARCHITECTURE")
    if not ok:
        print(f"[FREEZE-PLAN] BLOCKED 架构阶段开关未启用: {msg}")
        return 2
    d = req_dir(args.request)
    approval = require_approval(args, "FREEZE-PLAN", "plan")
    missing = [name for name in FILES if not (d / name).exists()]
    if missing:
        print("[FREEZE-PLAN] FAIL missing:", ", ".join(missing))
        return 1
    input_errors = verify_input_hashes(args.request)
    if input_errors:
        print("[FREEZE-PLAN] FAIL inputs:", "; ".join(input_errors))
        return 1
    hashes = {name: sha256(d / name) for name in FILES}
    save_json(d / "hashes.json", {
        "requestId": args.request,
        "frozen": True,
        "frozenAt": approval["at"],
        "hashes": hashes,
    })
    sp = ensure_state(args.request)
    state = load_json(sp)
    record_approval(args.request, state, "plan", approval, "PLAN_FREEZE",
                    ["docs/" + args.request + "/hashes.json"],
                    "freeze-plan hashes -> " + ", ".join(f"{k}={v}" for k, v in hashes.items()))
    state.update({"stage": "FROZEN", "hashes": hashes})
    save_json(sp, state)
    print(f"[FREEZE-PLAN] {args.request} frozen at {approval['at']}")
    for name, digest in hashes.items():
        print(f"  {name}: {digest}")
    return 0


def verify_hashes(request_id: str):
    d = req_dir(request_id)
    hash_file = d / "hashes.json"
    if not hash_file.exists():
        return None, None, [f"hashes.json missing for {request_id}"]
    frozen_doc = load_json(hash_file, {})
    frozen = frozen_doc.get("hashes", {})
    sp = state_path(request_id)
    if not sp.exists():
        return frozen, {}, [f"state missing for {request_id}"]
    state_hashes = {k if k.endswith(".md") else k + ".md": v for k, v in load_json(sp, {}).get("hashes", {}).items()}
    errors = []
    for name in FILES:
        if not (d / name).exists():
            errors.append(f"{name} missing")
            continue
        actual = sha256(d / name)
        print(f"[CHECK] {request_id}/{name}: {'OK' if actual == frozen.get(name) == state_hashes.get(name) else 'MISMATCH'}  {actual}")
        if actual != frozen.get(name) or actual != state_hashes.get(name):
            errors.append(f"{name} hash mismatch")
    if (d / "hashes.inputs.json").exists():
        inputs = load_json(d / "hashes.inputs.json", {}).get("hashes", {})
        for name in INPUT_FILES:
            if inputs.get(name) and inputs[name] != frozen.get(name):
                errors.append(f"{name} input/plan hash conflict")
    return frozen, state_hashes, errors


def cmd_check(args) -> int:
    _, _, errors = verify_hashes(args.request)
    if errors:
        print("[CHECK] FAIL:", "; ".join(errors))
        return 1
    print(f"[CHECK] {args.request}: PASS")
    return 0


def _latest_receipt(entries: list, actor: str) -> dict:
    matches = [e for e in entries if e.get("actor") == actor]
    return matches[-1] if matches else None


def cmd_gate(args) -> int:
    request_id = args.request
    d = req_dir(request_id)
    sp = state_path(request_id)
    frozen, _, hash_errors = verify_hashes(request_id)
    if not sp.exists():
        print(f"[GATE] {request_id} state missing")
        return 1
    state = load_json(sp, {})
    entries = log_entries(request_id)
    chain = state.get("chain", [])
    chain_ids = {c.get("evidenceId") for c in chain}
    frozen_at = load_json(d / "hashes.json", {}).get("frozenAt")

    checks = {}
    checks["review"] = args.review == "PASS"
    checks["qa"] = args.qa == "PASS"
    checks["hash"] = not hash_errors
    checks["commit"] = bool(CONVENTIONAL.match(args.commit))
    commit_text = args.commit + "\n" + (args.commit_body or "")
    checks["commitRef"] = request_id in commit_text
    if args.commit_body and frozen:
        checks["commitHashes"] = all(v in commit_text for v in frozen.values())

    review_entry = _latest_receipt(entries, "code-reviewer")
    qa_entry = _latest_receipt(entries, "qa")
    checks["reviewReceipt"] = bool(
        review_entry
        and review_entry.get("evidenceId")
        and review_entry.get("evidenceId") == (args.review_evidence or review_entry.get("evidenceId"))
        and review_entry.get("receipt", {}).get("结论") == "PASS"
        and not validate_receipt(review_entry.get("receipt"))
        and (not frozen_at or review_entry.get("ts", "") >= frozen_at)
        and (not chain_ids or review_entry.get("evidenceId") in chain_ids)
    )
    checks["qaReceipt"] = bool(
        qa_entry
        and qa_entry.get("evidenceId")
        and qa_entry.get("evidenceId") == (args.qa_evidence or qa_entry.get("evidenceId"))
        and qa_entry.get("receipt", {}).get("结论") == "PASS"
        and not validate_receipt(qa_entry.get("receipt"))
        and (not frozen_at or qa_entry.get("ts", "") >= frozen_at)
        and (not chain_ids or qa_entry.get("evidenceId") in chain_ids)
    )
    approvals = state.get("approvals", {})
    records = {r.get("kind") for r in state.get("approvalRecords", [])}
    checks["humanApprovals"] = (
        approvals.get("requirement") == "APPROVED"
        and approvals.get("acceptance") == "APPROVED"
        and {"inputs", "plan"}.issubset(records)
    )
    checks["noIrreversible"] = approvals.get("irreversibleOps") in ("NONE", "APPROVED")
    checks["active"] = state.get("status") == "ACTIVE" and not state.get("haltReason")
    budget = state.get("budget", {})
    checks["budget"] = (
        budget.get("tokensUsed", 0) <= budget.get("tokenLimit", float("inf"))
        and budget.get("iterationsUsed", 0) <= budget.get("iterationLimit", float("inf"))
    )

    failed = [name for name, ok in checks.items() if not ok]
    for name, ok in checks.items():
        print(f"[GATE] {request_id} {name}: {'PASS' if ok else 'FAIL'}")
    state.setdefault("gate", {}).update({
        "review": args.review,
        "qa": args.qa,
        "hashCheck": "PASS" if checks["hash"] else "FAIL",
        "commitCheck": "PASS" if checks["commit"] and checks.get("commitRef", False) else "FAIL",
        "checkedAt": now(),
    })
    if failed:
        print("[GATE] RESULT: FAIL ->", ", ".join(failed))
        return 1
    evidence_id = f"{request_id}-GATE-{hashlib.sha256((now() + args.commit).encode()).hexdigest()[:8]}"
    append_log(request_id, {
        "ts": now(),
        "actor": "gatekeeper",
        "stage": "GATE",
        "dri": "gatekeeper",
        "attempt": 1,
        "receipt": {
            "结论": "PASS",
            "修改文件": ["无"],
            "测试结果": f"draft_and_freeze.py gate -> PASS; review={review_entry.get('evidenceId')}; qa={qa_entry.get('evidenceId')}",
            "风险": "无风险",
            "下一步": "由 PM 执行合并，再交 ops 部署准备",
        },
        "evidenceId": evidence_id,
    })
    print(f"[GATE] {request_id} RESULT: PASS ({evidence_id}) -> 允许合并（由 PM 执行 merge）")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_request(p):
        p.add_argument("-r", "--request", default="REQ-001", help="requestId (default: REQ-001)")

    init = sub.add_parser("init", help="acceptance.candidate.md -> acceptance.md，冻结三份文档")
    add_request(init)
    add_approval_args(init)
    freeze_inputs = sub.add_parser("freeze-inputs", help="人类确认后冻结 requirement.md 和 acceptance.md")
    add_request(freeze_inputs)
    add_approval_args(freeze_inputs)
    check_inputs = sub.add_parser("check-inputs", help="校验输入文档 hash")
    add_request(check_inputs)
    freeze_plan = sub.add_parser("freeze-plan", help="校验输入后冻结三份文档")
    add_request(freeze_plan)
    add_approval_args(freeze_plan)
    check = sub.add_parser("check", help="校验三份文档 hash")
    add_request(check)
    gate = sub.add_parser("gate", help="合并门禁判定（读真实回执）")
    add_request(gate)
    gate.add_argument("--review", required=True, choices=["PASS", "FAIL", "BLOCKED"])
    gate.add_argument("--qa", required=True, choices=["PASS", "FAIL", "BLOCKED"])
    gate.add_argument("--commit", required=True)
    gate.add_argument("--commit-body", help="PR 正文，含 requestId 与三份 hash 时做版本绑定校验")
    gate.add_argument("--review-evidence", help=" reviewer PASS 回执的 evidenceId")
    gate.add_argument("--qa-evidence", help=" QA PASS 回执的 evidenceId")
    args = parser.parse_args()
    return {
        "init": cmd_init,
        "freeze-inputs": cmd_freeze_inputs,
        "check-inputs": cmd_check_inputs,
        "freeze-plan": cmd_freeze_plan,
        "check": cmd_check,
        "gate": cmd_gate,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
