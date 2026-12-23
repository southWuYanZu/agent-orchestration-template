#!/usr/bin/env python3
"""多 Agent 自主开关与阶段交接包：按 profile / 本地覆盖决定启用哪些角色与阶段，并导出/导入交接包。

Usage:
  python scripts/switches.py show
  python scripts/switches.py set --profile requirements
  python scripts/switches.py set --profile custom --agents pm,requirements-analyst --stages REQUIREMENT_SUBMIT,REQUIREMENT_ANALYSIS,FREEZE --stop-after FREEZE
  python scripts/switches.py check REQ-002 --stage DEVELOPMENT
  python scripts/switches.py export REQ-002 --out handoff/REQ-002-requirements.json
  python scripts/switches.py import handoff/REQ-002-requirements.json --register
  python scripts/switches.py set --profile development
  python scripts/switches.py verify-import REQ-002

本地覆盖文件 rules/switches.local.json 不入库，便于同一仓库不同人各自开关 Agent。
"""
import argparse
import json
import shutil
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import draft_and_freeze as df  # noqa: E402

ROOT = df.ROOT
DOCS = df.DOCS
ORCH = df.ORCH
CONFIG = ROOT / "rules" / "switches.json"
TZ = timezone(timedelta(hours=8))


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def effective() -> dict:
    cfg = df.load_json(CONFIG, {})
    override_path = ROOT / cfg.get("localOverride", "rules/switches.local.json")
    override = df.load_json(override_path, {})
    profile = override.get("profile") or cfg.get("profile", "full")
    profiles = cfg.get("profiles", {})
    if profile in profiles:
        result = dict(profiles[profile])
        result["profile"] = profile
        result["source"] = "local" if override.get("profile") else "repo"
        result.update({k: v for k, v in override.items() if k != "profile"})
        return result
    return {
        "profile": profile,
        "source": "local",
        "description": override.get("description", "自定义配置"),
        "enabledAgents": override.get("enabledAgents", []),
        "stages": override.get("stages", []),
        "stopAfter": override.get("stopAfter", None),
    }


def check_stage(stage: str) -> tuple:
    eff = effective()
    c = df.load_json(ROOT / "rules" / "contract.json", {})
    canonical = c.get("stageAliases", {}).get(stage, stage)
    dri = c.get("driByStage", {}).get(canonical)
    if canonical not in eff.get("stages", []):
        return False, f"阶段 {canonical} 未在当前 profile={eff['profile']} 启用（允许: {', '.join(eff['stages'])}）"
    if dri and dri not in eff.get("enabledAgents", []) and dri != "human":
        return False, f"DRI {dri} 未在当前 profile={eff['profile']} 启用"
    return True, "OK"


def handoff_files(request_id: str, eff: dict) -> list:
    """按当前 profile 决定交接包包含哪些产物。"""
    stages = set(eff.get("stages", []))
    files = []
    if "REQUIREMENT_ANALYSIS" in stages or "FREEZE" in stages:
        files += [f"docs/{request_id}/requirement.md", f"docs/{request_id}/acceptance.md",
                  f"docs/{request_id}/hashes.inputs.json"]
    if "FREEZE" in stages:
        files += [f"docs/{request_id}/hashes.json", f"docs/{request_id}/plan.md"]
    if "ARCHITECTURE" in stages:
        files.append(f"docs/{request_id}/plan.md")
    if "DEVELOPMENT" in stages or "REVIEW" in stages or "QA" in stages or "GATE" in stages:
        files.append(f"docs/{request_id}/hashes.json")
    return list(dict.fromkeys(files))


def cmd_export(args) -> int:
    rid = args.request
    eff = effective()
    files = handoff_files(rid, eff)
    missing = [f for f in files if not (ROOT / f).exists()]
    if missing:
        print(f"[EXPORT] FAIL 缺少阶段产物: {', '.join(missing)}")
        return 1
    entries = df.log_entries(rid)
    artifacts = {}
    for f in files:
        p = ROOT / f
        artifacts[p.name] = {"path": f, "sha256": df.sha256(p)}
    pkg = {
        "packageVersion": 1,
        "requestId": rid,
        "exportedAt": now(),
        "profile": eff["profile"],
        "stopAfter": eff.get("stopAfter"),
        "enabledAgents": eff.get("enabledAgents", []),
        "stages": eff.get("stages", []),
        "artifacts": artifacts,
        "artifactPaths": files,
        "receipts": entries,
        "note": "交接包自带文件哈希与原始回执；导入时逐项校验后才可继续下一阶段。",
    }
    out = Path(args.out).expanduser()
    if not out.is_absolute():
        out = ROOT / out
    df.save_json(out, pkg)
    if args.bundle:
        bundle = Path(args.bundle).expanduser()
        if not bundle.is_absolute():
            bundle = ROOT / bundle
        for rel in files:
            dst = bundle / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dst)
    print(f"[EXPORT] {rid} profile={eff['profile']} -> {out} ({len(files)} 份产物, {len(entries)} 条回执)")
    return 0


def cmd_import(args) -> int:
    src = Path(args.package).expanduser()
    if not src.is_absolute():
        src = ROOT / src
    if not src.exists():
        print(f"[IMPORT] FAIL 交接包不存在: {src}")
        return 1
    pkg = df.load_json(src, {})
    rid = pkg.get("requestId")
    if not rid:
        print("[IMPORT] FAIL 交接包缺少 requestId")
        return 1
    df.req_dir(rid)
    bundle = Path(args.bundle).expanduser() if getattr(args, "bundle", None) else src.parent
    if not bundle.is_absolute():
        bundle = ROOT / bundle
    for name, meta in pkg.get("artifacts", {}).items():
        dst = ROOT / meta["path"]
        if dst.exists() and df.sha256(dst) != meta["sha256"]:
            print(f"[IMPORT] FAIL 已存在文件与交接包不一致: {meta['path']}")
            return 1
        dst.parent.mkdir(parents=True, exist_ok=True)
    for name, meta in pkg.get("artifacts", {}).items():
        dst = ROOT / meta["path"]
        if not dst.exists():
            local = src.parent / name
            if not local.exists() and (bundle / meta["path"]).exists():
                local = bundle / meta["path"]
            if local.exists():
                shutil.copy2(local, dst)
        if not dst.exists() or df.sha256(dst) != meta["sha256"]:
            print(f"[IMPORT] FAIL 无法还原或校验 {meta['path']}；请用 --bundle 指定包含产物文件的目录")
            return 1
    log = df.log_path(rid)
    existing_ids = {e.get("evidenceId") for e in df.log_entries(rid)}
    added = 0
    with df.file_lock(log):
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            for entry in pkg.get("receipts", []):
                if entry.get("evidenceId") in existing_ids:
                    continue
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
                added += 1
    if args.register:
        subprocess_register = __import__("progress").cmd_register
        reg = df.load_json(DOCS / "registry.json", {"version": 1, "requests": []})
        if not any(r.get("requestId") == rid for r in reg.get("requests", [])):
            class A:
                request = rid
                title = f"由交接包导入 {rid}"
                goal = "承接上游阶段的冻结产物"
            subprocess_register(A())
    print(f"[IMPORT] {rid} 导入完成：产物 {len(pkg.get('artifacts', {}))} 份，新增回执 {added} 条")
    print(f"[IMPORT] 下一位执行者请运行 `python3 scripts/switches.py set --profile development`，"
          "然后 `python3 scripts/switches.py check <requestId> --stage DEVELOPMENT`")
    return 0


def cmd_verify_import(args) -> int:
    rid = args.request
    errors = []
    for name in ("requirement.md", "acceptance.md", "hashes.inputs.json"):
        p = DOCS / rid / name
        if not p.exists():
            errors.append(f"缺少 {p.relative_to(ROOT)}")
    sp = df.state_path(rid)
    if not sp.exists():
        errors.append(f"缺少 state: {sp.relative_to(ROOT)}")
    else:
        st = df.load_json(sp, {})
        hashes = st.get("hashes", {})
        for name in ("requirement.md", "acceptance.md"):
            if (DOCS / rid / name).exists() and hashes.get(name) != df.sha256(DOCS / rid / name):
                errors.append(f"{name} 与 state hash 不一致")
    if errors:
        print(f"[VERIFY-IMPORT] {rid} FAIL:", "; ".join(errors))
        return 1
    print(f"[VERIFY-IMPORT] {rid} PASS：上游冻结输入完整，可开启开发 Agent")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show", help="显示当前生效开关")
    st = sub.add_parser("set", help="设置本地开关（写入 rules/switches.local.json，不入库）")
    st.add_argument("--profile")
    st.add_argument("--agents", help="自定义启用角色，逗号分隔")
    st.add_argument("--stages", help="自定义启用阶段，逗号分隔")
    st.add_argument("--stop-after", help="交付终止阶段")
    chk = sub.add_parser("check", help="检查某阶段是否允许执行")
    chk.add_argument("request")
    chk.add_argument("--stage", required=True)
    exp = sub.add_parser("export", help="导出当前 profile 的阶段交接包")
    exp.add_argument("request")
    exp.add_argument("--out", required=True)
    exp.add_argument("--bundle", help="同时复制交接产物到该目录（便于打包传递）")
    imp = sub.add_parser("import", help="导入上游交接包")
    imp.add_argument("package")
    imp.add_argument("--bundle", help="交接包产物根目录（默认与交接包同目录）")
    imp.add_argument("--register", action="store_true", help="若 registry 尚无该需求则补登记")
    vi = sub.add_parser("verify-import", help="校验上游冻结输入是否完整")
    vi.add_argument("request")
    args = parser.parse_args()
    cfg = df.load_json(CONFIG, {})
    local_path = ROOT / cfg.get("localOverride", "rules/switches.local.json")
    if args.cmd == "show":
        print(json.dumps(effective(), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "set":
        eff = effective()
        if args.profile:
            eff["profile"] = args.profile
            profiles = cfg.get("profiles", {})
            if args.profile in profiles and not (args.agents or args.stages or args.stop_after):
                eff = {**profiles[args.profile], "profile": args.profile}
        if args.agents:
            eff["enabledAgents"] = [x.strip() for x in args.agents.split(",") if x.strip()]
            eff["profile"] = "custom"
        if args.stages:
            eff["stages"] = [x.strip() for x in args.stages.split(",") if x.strip()]
            eff["profile"] = "custom"
        if args.stop_after:
            eff["stopAfter"] = args.stop_after
        eff["source"] = "local"
        df.save_json(local_path, {k: v for k, v in eff.items() if k != "source"})
        print(f"[SWITCHES] 本地生效 profile={eff['profile']} ({local_path.relative_to(ROOT)})")
        return 0
    if args.cmd == "check":
        ok, msg = check_stage(args.stage)
        print(f"[SWITCHES] {args.request} {args.stage}: {'PASS' if ok else 'BLOCKED'} — {msg}")
        return 0 if ok else 2
    if args.cmd == "export":
        return cmd_export(args)
    if args.cmd == "import":
        return cmd_import(args)
    if args.cmd == "verify-import":
        return cmd_verify_import(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
