#!/usr/bin/env python3
"""Draft-to-frozen workflow helper for the multi-agent orchestration demo.

All commands take --request / -r (default: REQ-001).

Usage:
  python scripts/draft_and_freeze.py init   -r REQ-002
      Copy acceptance.candidate.md -> acceptance.md, then freeze hashes.
  python scripts/draft_and_freeze.py freeze-inputs -r REQ-002
      Freeze requirement.md and acceptance.md after human confirmation.
  python scripts/draft_and_freeze.py check-inputs -r REQ-002
      Verify the frozen input documents.
  python scripts/draft_and_freeze.py freeze-plan -r REQ-002
      Freeze requirement.md, acceptance.md and plan.md.
  python scripts/draft_and_freeze.py check  -r REQ-002
      Verify frozen documents have not been modified.
  python scripts/draft_and_freeze.py gate   -r REQ-002 \
      --review PASS --qa PASS --commit "feat(slot): add heartbeat"
      Deterministic Gatekeeper rules. Prints PASS/FAIL and updates state.json gate fields.

No third-party dependencies.
"""
import argparse
import hashlib
import json
import re
import sys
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


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def state_path(request_id: str) -> Path:
    """每个 requestId 一个 state 文件；默认模板 state.json 只作为 REQ-001 的起点。"""
    named = ORCH / f"state.{request_id}.json"
    if named.exists():
        return named
    if request_id == "REQ-001" and (ORCH / "state.json").exists():
        return ORCH / "state.json"
    return named


def ensure_state(request_id: str) -> dict:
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
        "budget": {"tokenLimit": 200000, "tokensUsed": 0, "iterationLimit": 5, "iterationsUsed": 0},
        "escalation": {"owner": "human:project-owner", "channel": "feishu", "lastEscalation": None},
    }
    target = ORCH / f"state.{request_id}.json"
    save_json(target, state)
    print(f"[INIT] created {target.relative_to(ROOT)}")
    return target


def cmd_init(args) -> int:
    d = req_dir(args.request)
    missing = [f for f in ("requirement.md", "acceptance.candidate.md", "plan.md") if not (d / f).exists()]
    if missing:
        print("[INIT] FAIL missing:", ", ".join(missing))
        return 1
    candidate = (d / "acceptance.candidate.md").read_text(encoding="utf-8")
    (d / "acceptance.md").write_text(candidate.replace("CANDIDATE", "FROZEN"), encoding="utf-8")
    hashes = {name: sha256(d / name) for name in FILES}
    save_json(d / "hashes.json", {
        "requestId": args.request,
        "frozen": True,
        "frozenAt": now(),
        "hashes": hashes,
    })
    sp = ensure_state(args.request)
    state = load_json(sp)
    state.update({
        "stage": "FROZEN",
        "hashes": hashes,
        "approvals": {**state.get("approvals", {}), "requirement": "APPROVED", "acceptance": "APPROVED"},
    })
    save_json(sp, state)
    print(f"[INIT] {args.request} frozen at {now()}")
    for k, v in hashes.items():
        print(f"  {k}: {v}")
    return 0


def cmd_freeze_inputs(args) -> int:
    d = req_dir(args.request)
    missing = [name for name in INPUT_FILES if not (d / name).exists()]
    if missing:
        print("[FREEZE-INPUTS] FAIL missing:", ", ".join(missing))
        return 1
    hashes = {name: sha256(d / name) for name in INPUT_FILES}
    save_json(d / "hashes.inputs.json", {
        "requestId": args.request,
        "frozen": True,
        "frozenAt": now(),
        "hashes": hashes,
    })
    sp = ensure_state(args.request)
    state = load_json(sp)
    state.update({
        "stage": "INPUTS_FROZEN",
        "hashes": {**state.get("hashes", {}), **hashes},
        "approvals": {**state.get("approvals", {}), "requirement": "APPROVED", "acceptance": "APPROVED"},
    })
    save_json(sp, state)
    print(f"[FREEZE-INPUTS] {args.request} frozen at {now()}")
    for name, digest in hashes.items():
        print(f"  {name}: {digest}")
    return 0


def verify_input_hashes(request_id: str):
    d = req_dir(request_id)
    hash_file = d / "hashes.inputs.json"
    if not hash_file.exists():
        return [f"hashes.inputs.json missing for {request_id}"]
    frozen = load_json(hash_file).get("hashes", {})
    sp = state_path(request_id)
    if not sp.exists():
        return [f"state missing for {request_id}"]
    state_hashes = load_json(sp).get("hashes", {})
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
    d = req_dir(args.request)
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
        "frozenAt": now(),
        "hashes": hashes,
    })
    sp = ensure_state(args.request)
    state = load_json(sp)
    state.update({"stage": "FROZEN", "hashes": hashes})
    save_json(sp, state)
    print(f"[FREEZE-PLAN] {args.request} frozen at {now()}")
    for name, digest in hashes.items():
        print(f"  {name}: {digest}")
    return 0


def verify_hashes(request_id: str):
    d = req_dir(request_id)
    hash_file = d / "hashes.json"
    if not hash_file.exists():
        return None, None, [f"hashes.json missing for {request_id}"]
    frozen = load_json(hash_file).get("hashes", {})
    sp = state_path(request_id)
    if not sp.exists():
        return frozen, {}, [f"state missing for {request_id}"]
    state_hashes = {k if k.endswith(".md") else k + ".md": v for k, v in load_json(sp).get("hashes", {}).items()}
    errors = []
    for name in FILES:
        if not (d / name).exists():
            errors.append(f"{name} missing")
            continue
        actual = sha256(d / name)
        print(f"[CHECK] {request_id}/{name}: {'OK' if actual == frozen.get(name) == state_hashes.get(name) else 'MISMATCH'}  {actual}")
        if actual != frozen.get(name) or actual != state_hashes.get(name):
            errors.append(f"{name} hash mismatch")
    return frozen, state_hashes, errors


def cmd_check(args) -> int:
    _, _, errors = verify_hashes(args.request)
    if errors:
        print("[CHECK] FAIL:", "; ".join(errors))
        return 1
    print(f"[CHECK] {args.request}: PASS")
    return 0


def cmd_gate(args) -> int:
    d = req_dir(args.request)
    sp = state_path(args.request)
    frozen, state_hashes, hash_errors = verify_hashes(args.request)
    if not sp.exists():
        print(f"[GATE] {args.request} state missing")
        return 1
    checks = {
        "review": args.review == "PASS",
        "qa": args.qa == "PASS",
        "commit": bool(CONVENTIONAL.match(args.commit)),
        "hash": not hash_errors,
    }
    state = load_json(sp)
    checks["noIrreversible"] = state.get("approvals", {}).get("irreversibleOps") in ("NONE", "APPROVED")
    failed = [name for name, ok in checks.items() if not ok]
    for name, ok in checks.items():
        print(f"[GATE] {args.request} {name}: {'PASS' if ok else 'FAIL'}")
    state["gate"].update({
        "review": args.review,
        "qa": args.qa,
        "hashCheck": "PASS" if checks["hash"] else "FAIL",
        "commitCheck": "PASS" if checks["commit"] else "FAIL",
        "checkedAt": now(),
    })
    save_json(sp, state)
    if failed:
        print("[GATE] RESULT: FAIL ->", ", ".join(failed))
        return 1
    print(f"[GATE] {args.request} RESULT: PASS -> 允许合并（由 PM 执行 merge）")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_request(p):
        p.add_argument("-r", "--request", default="REQ-001", help="requestId (default: REQ-001)")

    init = sub.add_parser("init", help="acceptance.candidate.md -> acceptance.md，冻结三份文档")
    add_request(init)
    freeze_inputs = sub.add_parser("freeze-inputs", help="冻结 requirement.md 和 acceptance.md")
    add_request(freeze_inputs)
    check_inputs = sub.add_parser("check-inputs", help="校验输入文档 hash")
    add_request(check_inputs)
    freeze_plan = sub.add_parser("freeze-plan", help="校验输入后冻结三份文档")
    add_request(freeze_plan)
    check = sub.add_parser("check", help="校验三份文档 hash")
    add_request(check)
    gate = sub.add_parser("gate", help="合并门禁判定")
    add_request(gate)
    gate.add_argument("--review", required=True, choices=["PASS", "FAIL", "BLOCKED"])
    gate.add_argument("--qa", required=True, choices=["PASS", "FAIL", "BLOCKED"])
    gate.add_argument("--commit", required=True)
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
