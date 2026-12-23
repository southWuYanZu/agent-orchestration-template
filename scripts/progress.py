#!/usr/bin/env python3
"""需求记忆与完成度工具：从 registry / state / log 汇总，并生成阶段快照。

Usage:
  python scripts/progress.py list
  python scripts/progress.py show REQ-001
  python scripts/progress.py snapshot REQ-001
  python scripts/progress.py register REQ-002 --title "标题" --goal "目标"

No third-party dependencies.
"""
import argparse
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
ORCH = ROOT / "orchestration"
REGISTRY = DOCS / "registry.json"
TZ = timezone(timedelta(hours=8))
STAGES = [
    "REQUIREMENT_SUBMIT", "REQUIREMENT_ANALYSIS", "FREEZE", "ARCHITECTURE",
    "DEVELOPMENT", "REVIEW", "QA", "GATE", "DEPLOY", "HUMAN_APPROVAL", "PROD", "DONE",
]
ALIASES = {
    "REQUIREMENT_DRAFT": "REQUIREMENT_SUBMIT",
    "INPUTS_FROZEN": "FREEZE",
    "FROZEN": "FREEZE",
    "PLAN_FREEZE": "FREEZE",
    "ROUTE_FAILURE": None,  # 路由事件不改变阶段
}


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def state_file(request_id: str) -> Path:
    p = ORCH / f"state.{request_id}.json"
    if p.exists():
        return p
    if request_id == "REQ-001" and (ORCH / "state.json").exists():
        return ORCH / "state.json"
    return p


def log_file(request_id: str) -> Path:
    return ORCH / "logs" / f"{request_id}.jsonl"


def entries(request_id: str) -> list:
    p = log_file(request_id)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def stage_index(stage: str) -> int:
    s = (stage or "").upper()
    if s in ALIASES:
        mapped = ALIASES[s]
        return stage_index(mapped) if mapped else -1
    for i, name in enumerate(STAGES):
        if s == name or s.startswith(name):
            return i
    return 0


def build_summary(request_id: str) -> dict:
    sp = state_file(request_id)
    state = read_json(sp, {})
    if not state:
        raise SystemExit(f"[PROGRESS] FAIL 未找到 {request_id} 的状态文件: {sp.relative_to(ROOT)}；"
                         "不得借用其他需求的 state.json")
    records = entries(request_id)
    idx = stage_index(state.get("stage", ""))
    if idx < 0:  # ROUTE_FAILURE 等路由事件：沿用日志中最后一个真实阶段
        for r in reversed(records):
            real = stage_index(r.get("stage", ""))
            if real >= 0:
                idx = real
                break
        if idx < 0:
            idx = 0
    total = len(STAGES) - 1
    history = [
        {
            "at": r.get("ts"),
            "stage": r.get("stage"),
            "dri": r.get("dri"),
            "result": r.get("receipt", {}).get("结论"),
            "risk": r.get("receipt", {}).get("风险"),
            "evidenceId": r.get("evidenceId"),
        }
        for r in records
    ]
    last = history[-1] if history else None
    return {
        "requestId": request_id,
        "generatedAt": now(),
        "goal": state.get("goal", ""),
        "status": state.get("status", "UNKNOWN"),
        "stage": state.get("stage", "UNKNOWN"),
        "dri": state.get("dri", "UNKNOWN"),
        "haltReason": state.get("haltReason"),
        "progress": f"{idx}/{total}",
        "progressPercent": round(idx / total * 100),
        "failures": state.get("failures", {}),
        "budget": state.get("budget", {}),
        "approvals": state.get("approvals", {}),
        "history": history,
        "lastEvent": last,
        "artifacts": {
            "requirement": f"docs/{request_id}/requirement.md",
            "acceptance": f"docs/{request_id}/acceptance.md",
            "plan": f"docs/{request_id}/plan.md",
            "state": str(sp.relative_to(ROOT)).replace("\\", "/"),
            "log": str(log_file(request_id).relative_to(ROOT)).replace("\\", "/"),
        },
    }


def cmd_list(_args) -> int:
    reg = read_json(REGISTRY, {"requests": []})
    for r in reg.get("requests", []):
        print(f"{r['requestId']}\t{r.get('status','?'):8}\t{r.get('progress','?'):5}\t{r.get('title','')}")
    return 0


def cmd_show(args) -> int:
    s = build_summary(args.request)
    print(json.dumps(s, ensure_ascii=False, indent=2))
    return 0


def cmd_snapshot(args) -> int:
    s = build_summary(args.request)
    path = DOCS / "snapshots" / args.request / f"{now().replace(':', '-')}.json"
    write_json(path, s)
    print(f"[SNAPSHOT] {path.relative_to(ROOT)}")
    print(f"  {args.request}: {s['status']} @ {s['stage']} ({s['progress']}), last: {s['lastEvent']}")
    return 0


def cmd_register(args) -> int:
    reg = read_json(REGISTRY, {"version": 1, "requests": []})
    reg.setdefault("requests", [])
    if any(r.get("requestId") == args.request for r in reg["requests"]):
        print(f"[REGISTER] {args.request} already registered")
        return 1
    sp = ORCH / f"state.{args.request}.json"
    entry = {
        "requestId": args.request,
        "title": args.title,
        "goal": args.goal,
        "status": "DRAFT",
        "stage": "REQUIREMENT_SUBMIT",
        "progress": "0/11",
        "progressPercent": 0,
        "createdAt": now(),
        "updatedAt": now(),
        "owner": "human:project-owner",
        "artifacts": {
            "requirement": f"docs/{args.request}/requirement.md",
            "state": str(sp.relative_to(ROOT)).replace("\\", "/"),
            "log": str(log_file(args.request).relative_to(ROOT)).replace("\\", "/"),
        },
        "history": [{"at": now(), "event": "需求登记", "by": "PM"}],
    }
    reg["requests"].append(entry)
    reg["updatedAt"] = now()
    write_json(REGISTRY, reg)
    print(f"[REGISTER] {args.request}: {args.title}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="列出所有登记需求")
    show = sub.add_parser("show", help="查看某需求完成度（不落盘）")
    show.add_argument("request")
    snap = sub.add_parser("snapshot", help="生成阶段快照到 docs/snapshots/<id>/")
    snap.add_argument("request")
    reg = sub.add_parser("register", help="登记新需求到 registry.json")
    reg.add_argument("request")
    reg.add_argument("--title", required=True)
    reg.add_argument("--goal", required=True)
    args = parser.parse_args()
    return {"list": cmd_list, "show": cmd_show, "snapshot": cmd_snapshot, "register": cmd_register}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
