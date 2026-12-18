#!/usr/bin/env python3
"""REQ-001 demo: hash freeze + Gatekeeper deterministic rules.

Usage:
  python scripts/hash_and_gate.py init
  python scripts/hash_and_gate.py check
  python scripts/hash_and_gate.py gate --review PASS --qa PASS --commit "feat(slot): add single implementation slot"

No third-party dependencies.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "REQ-001"
STATE_FILE = ROOT / "orchestration" / "state.json"
HASH_FILE = DOCS / "hashes.json"
FILES = ("requirement.md", "acceptance.md", "plan.md")

CONVENTIONAL = re.compile(r"^(feat|fix|docs|refactor|test|chore|perf|build|ci)(\(.+\))?!?: .+")


def sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cmd_init(_args) -> int:
    hashes = {name: sha256(DOCS / name) for name in FILES}
    data = {
        "requestId": "REQ-001",
        "frozen": True,
        "frozenAt": "2026-12-18T16:30:00+08:00",
        "hashes": hashes,
        "note": "由 scripts/hash_and_gate.py init 生成。冻结后不可原地修改。",
    }
    save_json(HASH_FILE, data)
    state = load_json(STATE_FILE)
    state["hashes"] = hashes
    save_json(STATE_FILE, state)
    print("[INIT] 三份文档已冻结，hash 写入 hashes.json 与 state.json：")
    for k, v in hashes.items():
        print(f"  {k}: {v}")
    return 0


def cmd_check(_args) -> int:
    frozen = load_json(HASH_FILE)["hashes"]
    state = load_json(STATE_FILE)["hashes"]
    ok = True
    for name in FILES:
        actual = sha256(DOCS / name)
        match = actual == frozen.get(name) == state.get(name)
        print(f"[CHECK] {name}: {'OK' if match else 'MISMATCH'}  {actual}")
        ok = ok and match
    print("[CHECK] RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def cmd_gate(args) -> int:
    checks = {
        "review": args.review == "PASS",
        "qa": args.qa == "PASS",
        "commit": bool(CONVENTIONAL.match(args.commit)),
    }
    frozen = load_json(HASH_FILE)["hashes"]
    state = load_json(STATE_FILE)
    checks["hash"] = all(
        sha256(DOCS / name) == frozen.get(name) == state["hashes"].get(name)
        for name in FILES
    )
    checks["noIrreversible"] = state["approvals"].get("irreversibleOps") in ("NONE", "APPROVED")
    failed = [name for name, passed in checks.items() if not passed]
    for name, passed in checks.items():
        print(f"[GATE] {name}: {'PASS' if passed else 'FAIL'}")
    if failed:
        print("[GATE] RESULT: FAIL ->", ", ".join(failed))
        return 1
    print("[GATE] RESULT: PASS -> 允许合并（由 PM/主 Agent 执行 merge）")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="冻结三份文档并写入 hash")
    sub.add_parser("check", help="校验文档未被篡改")
    gate = sub.add_parser("gate", help="合并门禁判定")
    gate.add_argument("--review", required=True, choices=["PASS", "FAIL", "BLOCKED"])
    gate.add_argument("--qa", required=True, choices=["PASS", "FAIL", "BLOCKED"])
    gate.add_argument("--commit", required=True)
    args = parser.parse_args()
    return {"init": cmd_init, "check": cmd_check, "gate": cmd_gate}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
