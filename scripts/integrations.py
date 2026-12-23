#!/usr/bin/env python3
"""外部系统集成适配层：按 rules/integrations.json 的 mode 选择本地强制或真实系统。

设计原则：
- 所有 mode 默认 local，不依赖外部账号即可工作。
- 切到 feishu / jenkins / postgres 后，缺配置或凭据一律返回 BLOCKED，绝不静默降级到本地。
- 外部 API 的具体路径/字段以真实环境为准，通过 adapter 函数集中封装，便于按实际响应调整。

Usage:
  python scripts/integrations.py config
  python scripts/integrations.py slot acquire REQ-002
  python scripts/integrations.py slot heartbeat REQ-002
  python scripts/integrations.py slot release REQ-002
  python scripts/integrations.py slot sweep
  python scripts/integrations.py approval issue REQ-002 inputs --approver "human:owner"
  python scripts/integrations.py approval verify REQ-002 --token "<token>" --approver "human:owner"
  python scripts/integrations.py deploy check
"""
import argparse
import base64
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import draft_and_freeze as df  # noqa: E402

ROOT = df.ROOT
ORCH = df.ORCH
CONFIG = ROOT / "rules" / "integrations.json"
TZ = timezone(timedelta(hours=8))
SECRET_FILE = ORCH / ".approval-secret"
SLOT_FILE = ORCH / "slot.json"
SLOT_LOCK = ORCH / "slot.lock"
SQLITE_DB = ORCH / "slot.sqlite3"
DEFAULT_TIMEOUT_MINUTES = 30


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def config() -> dict:
    return df.load_json(CONFIG, {})


def cfg_section(name: str) -> dict:
    return config().get(name, {})


def blocked(reason: str) -> int:
    print(f"[INTEGRATIONS] BLOCKED: {reason}")
    return 2


def load_or_create_secret(section: dict) -> bytes:
    env_name = section.get("secretEnv", "ORCH_APPROVAL_HMAC_SECRET")
    env_val = os.environ.get(env_name)
    if env_val:
        return env_val.encode("utf-8")
    path = ROOT / section.get("localSecretFile", "orchestration/.approval-secret")
    if path.exists():
        raw = path.read_bytes().strip()
        if raw:
            return raw
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = secrets.token_bytes(32)
    with open(path, "wb") as fh:
        os.chmod(path, 0o600)
        fh.write(raw)
    return raw


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_payload(payload: dict, secret: bytes) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _b64(hmac.new(secret, body, hashlib.sha256).digest())


def issue_approval_token(request_id: str, kind: str, approver: str, evidence_id: str, section: dict) -> str:
    ttl = int(section.get("tokenTtlHours", 168))
    payload = {
        "requestId": request_id,
        "kind": kind,
        "approver": approver,
        "evidenceId": evidence_id,
        "exp": int(time.time()) + ttl * 3600,
        "nonce": secrets.token_hex(8),
    }
    body = _b64(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{sign_payload(payload, load_or_create_secret(section))}"


def verify_approval_token(token: str, request_id: str, kind: str, approver: str,
                          evidence_id: str, section: dict) -> list:
    errors = []
    try:
        body_b64, sig = token.split(".", 1)
        payload = json.loads(_unb64(body_b64).decode("utf-8"))
    except Exception:
        return ["malformed approval token"]
    expected = sign_payload(payload, load_or_create_secret(section))
    if not hmac.compare_digest(sig, expected):
        errors.append("approval token signature mismatch")
    for key, want in [("requestId", request_id), ("kind", kind), ("approver", approver), ("evidenceId", evidence_id)]:
        if payload.get(key) != want:
            errors.append(f"approval token {key} mismatch")
    if int(payload.get("exp", 0)) < int(time.time()):
        errors.append("approval token expired")
    return errors


# ---------- 实施槽 ----------

def _slot_locked_acquire(request_id: str, timeout_minutes: int) -> dict:
    slot = df.load_json(SLOT_FILE, {"owner": None, "locked": False, "lastHeartbeat": None, "acquiredAt": None})
    ts = datetime.fromisoformat(now())
    if slot.get("locked") and slot.get("owner") != request_id:
        hb = slot.get("lastHeartbeat")
        expired = True
        if hb:
            try:
                expired = (ts - datetime.fromisoformat(hb)) >= timedelta(minutes=timeout_minutes)
            except ValueError:
                expired = True
        if not expired:
            return {"status": "BLOCKED", "reason": f"slot held by {slot['owner']}", "slot": slot}
        df.append_log(str(slot["owner"]), {
            "ts": now(), "actor": "system", "stage": "SLOT", "dri": "system", "attempt": 1,
            "receipt": {"结论": "BLOCKED", "修改文件": ["无"], "测试结果": "TIMEOUT 自动释放实施槽",
                        "风险": "心跳超时", "下一步": f"由 {request_id} 申请锁"},
            "evidenceId": f"{slot['owner']}-SLOT-TIMEOUT-{int(time.time())}",
        })
    slot = {"owner": request_id, "locked": True, "lastHeartbeat": now(), "acquiredAt": now()}
    df.save_json(SLOT_FILE, slot)
    return {"status": "PASS", "slot": slot}


def slot_local(cmd: str, request_id: str, section: dict) -> dict:
    timeout = int(section.get("timeoutMinutes", DEFAULT_TIMEOUT_MINUTES))
    SLOT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SLOT_LOCK, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            if cmd == "acquire":
                return _slot_locked_acquire(request_id, timeout)
            slot = df.load_json(SLOT_FILE, {"owner": None, "locked": False})
            if cmd == "heartbeat":
                if not slot.get("locked") or slot.get("owner") != request_id:
                    return {"status": "FAIL", "reason": "slot not owned by request"}
                slot["lastHeartbeat"] = now()
                df.save_json(SLOT_FILE, slot)
                return {"status": "PASS", "slot": slot}
            if cmd == "release":
                if slot.get("locked") and slot.get("owner") != request_id:
                    return {"status": "FAIL", "reason": f"slot held by {slot['owner']}"}
                slot = {"owner": None, "locked": False, "lastHeartbeat": None, "releasedAt": now()}
                df.save_json(SLOT_FILE, slot)
                return {"status": "PASS", "slot": slot}
            if cmd == "sweep":
                if slot.get("locked"):
                    hb = slot.get("lastHeartbeat")
                    expired = True
                    if hb:
                        try:
                            expired = (datetime.fromisoformat(now()) - datetime.fromisoformat(hb)) >= timedelta(minutes=timeout)
                        except ValueError:
                            expired = True
                    if expired:
                        owner = slot["owner"]
                        df.append_log(str(owner), {
                            "ts": now(), "actor": "system", "stage": "SLOT", "dri": "system", "attempt": 1,
                            "receipt": {"结论": "BLOCKED", "修改文件": ["无"], "测试结果": "TIMEOUT 自动释放实施槽",
                                        "风险": "心跳超时", "下一步": "等待新的实施需求申请"},
                            "evidenceId": f"{owner}-SLOT-TIMEOUT-{int(time.time())}",
                        })
                        slot = {"owner": None, "locked": False, "lastHeartbeat": None, "releasedAt": now()}
                        df.save_json(SLOT_FILE, slot)
                        return {"status": "PASS", "swept": owner, "slot": slot}
                return {"status": "PASS", "swept": None, "slot": slot}
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    return {"status": "FAIL", "reason": "unknown slot command"}


def slot_sqlite(cmd: str, request_id: str, section: dict) -> dict:
    db_path = ROOT / section.get("sqlite", {}).get("dbPath", "orchestration/slot.sqlite3")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    timeout = int(section.get("timeoutMinutes", DEFAULT_TIMEOUT_MINUTES))
    conn = sqlite3.connect(str(db_path), timeout=5)
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("CREATE TABLE IF NOT EXISTS impl_slot (id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT, locked INTEGER, last_heartbeat TEXT)")
        conn.execute("INSERT OR IGNORE INTO impl_slot VALUES (1, NULL, 0, NULL)")
        conn.commit()
        row = conn.execute("SELECT owner, locked, last_heartbeat FROM impl_slot WHERE id=1").fetchone()
        expired = False
        if row[1]:
            hb = row[2]
            try:
                expired = not hb or (datetime.fromisoformat(now()) - datetime.fromisoformat(hb)) >= timedelta(minutes=timeout)
            except ValueError:
                expired = True
        if cmd == "acquire":
            if row[1] and row[0] != request_id and not expired:
                return {"status": "BLOCKED", "reason": f"slot held by {row[0]}"}
            cur = conn.execute("UPDATE impl_slot SET owner=?, locked=1, last_heartbeat=? WHERE id=1 AND (locked=0 OR last_heartbeat IS NULL OR last_heartbeat<=?)",
                               (request_id, now(), (datetime.fromisoformat(now()) - timedelta(minutes=timeout)).isoformat(timespec="seconds")))
            conn.commit()
            if cur.rowcount != 1:
                return {"status": "BLOCKED", "reason": "CAS conflict"}
            return {"status": "PASS", "slot": {"owner": request_id, "locked": True, "lastHeartbeat": now()}}
        if cmd == "heartbeat":
            cur = conn.execute("UPDATE impl_slot SET last_heartbeat=? WHERE id=1 AND locked=1 AND owner=?", (now(), request_id))
            conn.commit()
            return {"status": "PASS" if cur.rowcount == 1 else "FAIL", "reason": "" if cur.rowcount == 1 else "slot not owned"}
        if cmd == "release":
            cur = conn.execute("UPDATE impl_slot SET owner=NULL, locked=0, last_heartbeat=NULL WHERE id=1 AND (locked=0 OR owner=?)", (request_id,))
            conn.commit()
            return {"status": "PASS" if cur.rowcount == 1 else "FAIL"}
        if cmd == "sweep":
            if row[1] and expired:
                conn.execute("UPDATE impl_slot SET owner=NULL, locked=0, last_heartbeat=NULL WHERE id=1")
                conn.commit()
                return {"status": "PASS", "swept": row[0]}
            return {"status": "PASS", "swept": None}
    finally:
        conn.close()
    return {"status": "FAIL", "reason": "unknown command"}


def slot_run(cmd: str, request_id: str) -> dict:
    section = cfg_section("slot")
    mode = section.get("mode", "local")
    if mode == "local":
        return slot_local(cmd, request_id, section)
    if mode == "sqlite":
        return slot_sqlite(cmd, request_id, section)
    if mode == "postgres":
        env_name = section.get("postgres", {}).get("dsnEnv", "ORCH_PG_DSN")
        if not os.environ.get(env_name):
            return {"status": "BLOCKED", "reason": f"postgres mode requires {env_name}"}
        return {"status": "BLOCKED", "reason": "postgres adapter not configured for this environment"}
    return {"status": "BLOCKED", "reason": f"unsupported slot mode: {mode}"}


# ---------- 审批 ----------

def approval_run(cmd: str, request_id: str, kind: str, approver: str, evidence_id: str, token: str = "") -> dict:
    section = cfg_section("approval")
    mode = section.get("mode", "local")
    if mode == "local":
        if cmd == "issue":
            return {"status": "PASS", "token": issue_approval_token(request_id, kind, approver, evidence_id, section)}
        return {"status": "PASS" if not verify_approval_token(token, request_id, kind, approver, evidence_id, section)
                else "FAIL", "errors": verify_approval_token(token, request_id, kind, approver, evidence_id, section)}
    if mode == "feishu":
        fs = section.get("feishu", {})
        missing = []
        for k in ("appIdEnv", "appSecretEnv", "approvalCode"):
            val = fs.get(k, "")
            if k.endswith("Env"):
                if not os.environ.get(val):
                    missing.append(val)
            elif not val:
                missing.append(k)
        if missing:
            return {"status": "BLOCKED", "reason": f"feishu approval mode missing: {', '.join(missing)}"}
        app_id = os.environ[fs["appIdEnv"]]
        app_secret = os.environ[fs["appSecretEnv"]]
        base = fs.get("baseUrl", "https://open.feishu.cn/open-apis").rstrip("/")
        def post(path, body, headers=None):
            req = urllib.request.Request(
                base + path, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json; charset=utf-8", **(headers or {})}, method="POST")
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        def get(path, headers=None):
            req = urllib.request.Request(base + path, headers=headers or {}, method="GET")
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        try:
            tenant = post("/auth/v3/tenant_access_token/internal", {"app_id": app_id, "app_secret": app_secret})
            if tenant.get("code") != 0:
                return {"status": "BLOCKED", "reason": f"feishu tenant token failed: {tenant.get('msg')}"}
            headers = {"Authorization": "Bearer " + tenant["tenant_access_token"]}
            if cmd == "issue":
                inst = post("/approval/v4/instances", {
                    "approval_code": fs["approvalCode"],
                    "form": json.dumps({"requestId": request_id, "kind": kind, "evidenceId": evidence_id,
                                        "approver": approver}, ensure_ascii=False),
                    "user_id_list": fs.get("approverUserIds", []),
                }, headers)
                if inst.get("code") != 0:
                    return {"status": "BLOCKED", "reason": f"feishu create approval failed: {inst.get('msg')}"}
                return {"status": "PASS", "instanceId": inst.get("data", {}).get("instance_id")}
            instance_id = token
            if not instance_id:
                return {"status": "BLOCKED", "reason": "feishu verify requires approval instance ID in --token"}
            data = get(f"/approval/v4/instances/{instance_id}", headers)
            if data.get("code") != 0:
                return {"status": "BLOCKED", "reason": f"feishu query approval failed: {data.get('msg')}"}
            status = data.get("data", {}).get("status")
            if status != "APPROVED":
                return {"status": "FAIL", "errors": [f"feishu approval status={status}"]}
            return {"status": "PASS", "instanceId": instance_id}
        except urllib.error.URLError as e:
            return {"status": "BLOCKED", "reason": f"feishu API unreachable: {e}"}
    return {"status": "BLOCKED", "reason": f"unsupported approval mode: {mode}"}


# ---------- 部署 ----------

def deploy_check() -> dict:
    section = cfg_section("deploy")
    mode = section.get("mode", "local")
    if mode == "local":
        return {"status": "PASS", "mode": "local", "note": "本地检查：无外部部署系统；生产发布仍须人类审批"}
    jk = section.get("jenkins", {})
    missing = [k for k in ("urlEnv", "userEnv", "tokenEnv", "jobName") if not (os.environ.get(jk.get(k, "")) if k.endswith("Env") else jk.get(k))]
    if mode == "jenkins":
        for k in ("urlEnv", "userEnv", "tokenEnv", "jobName"):
            val = jk.get(k, "")
            if k.endswith("Env"):
                if not os.environ.get(val):
                    missing.append(val)
            elif not val:
                missing.append(k)
        if missing:
            return {"status": "BLOCKED", "reason": f"jenkins deploy mode missing: {', '.join(missing)}"}
        url = os.environ[jk["urlEnv"]].rstrip("/")
        user = os.environ[jk["userEnv"]]
        api_token = os.environ[jk["tokenEnv"]]
        auth = base64.b64encode(f"{user}:{api_token}".encode()).decode("ascii")
        req = urllib.request.Request(f"{url}/api/json", headers={"Authorization": "Basic " + auth}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return {"status": "PASS", "mode": "jenkins", "server": data.get("nodeName", url), "job": jk["jobName"]}
        except urllib.error.URLError as e:
            return {"status": "BLOCKED", "reason": f"jenkins API unreachable: {e}"}
    return {"status": "BLOCKED", "reason": f"unsupported deploy mode: {mode}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("config", help="显示当前集成开关")
    slot = sub.add_parser("slot", help="实施槽操作")
    slot.add_argument("action", choices=["acquire", "heartbeat", "release", "sweep"])
    slot.add_argument("request", nargs="?")
    ap = sub.add_parser("approval", help="审批凭证签发/校验")
    ap.add_argument("action", choices=["issue", "verify"])
    ap.add_argument("request")
    ap.add_argument("kind", nargs="?", default="inputs")
    ap.add_argument("--approver", default="human:project-owner")
    ap.add_argument("--evidence", help="approval evidenceId")
    ap.add_argument("--token", default="")
    sub.add_parser("deploy", help="部署适配检查")
    args = parser.parse_args()
    if args.cmd == "config":
        print(json.dumps({k: v.get("mode", "local") for k, v in config().items() if isinstance(v, dict)}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "slot":
        if args.action != "sweep" and not args.request:
            parser.error("slot acquire/heartbeat/release 需要 requestId")
        result = slot_run(args.action, args.request or "")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return {"PASS": 0, "BLOCKED": 2, "FAIL": 1}.get(result["status"], 1)
    if args.cmd == "approval":
        evidence = args.evidence or f"{args.request}-APPROVAL-{args.kind}"
        result = approval_run(args.action, args.request, args.kind, args.approver, evidence, args.token)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return {"PASS": 0, "BLOCKED": 2, "FAIL": 1}.get(result["status"], 1)
    if args.cmd == "deploy":
        result = deploy_check()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return {"PASS": 0, "BLOCKED": 2, "FAIL": 1}.get(result["status"], 1)
    return 1


if __name__ == "__main__":
    sys.exit(main())
