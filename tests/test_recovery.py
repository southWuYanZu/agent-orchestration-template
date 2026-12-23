#!/usr/bin/env python3
"""多需求并发、HALTED 预授权解除与跨会话恢复的回归测试（在临时沙箱中跑真实脚本）。

Usage: python3 tests/test_recovery.py
No third-party dependencies.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def run(cmd, cwd=None, expect_ok=True):
    p = subprocess.run([sys.executable] + cmd, cwd=cwd or ROOT, capture_output=True, text=True)
    out = p.stdout + p.stderr
    if expect_ok and p.returncode != 0:
        raise AssertionError(f"{' '.join(cmd)} -> {p.returncode}\n{out}")
    if not expect_ok and p.returncode == 0:
        raise AssertionError(f"{' '.join(cmd)} expected FAIL but passed\n{out}")
    return out


def sandbox():
    """复制仓库最小运行骨架到临时目录，避免污染真实数据。"""
    tmp = Path(tempfile.mkdtemp(prefix="orchestration-recovery-"))
    for rel in ["scripts", "rules", "schemas", "templates", ".agents", "agents"]:
        for f in (ROOT / rel).glob("*.local.json"):
            pass
        shutil.copytree(ROOT / rel, tmp / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for rel in ["docs", "orchestration"]:
        (tmp / rel).mkdir(parents=True)
    (tmp / "docs" / "registry.json").write_text(json.dumps({"version": 1, "requests": []}, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "orchestration" / "logs").mkdir()
    (tmp / "orchestration" / "logs").mkdir(exist_ok=True)
    (tmp / "docs" / "memory" / "project").mkdir(parents=True)
    shutil.copy(ROOT / "docs" / "memory" / "project" / "PROJECT.md", tmp / "docs" / "memory" / "project" / "PROJECT.md")
    return tmp


def setup_request(sb, rid):
    d = sb / "docs" / rid
    d.mkdir()
    (d / "requirement.md").write_text(f"# 需求 {rid}\n\n目标：并发与恢复测试。\n", encoding="utf-8")
    (d / "acceptance.candidate.md").write_text(f"# 验收 {rid} CANDIDATE\n\n## AC-01\n给定 A → B。\n", encoding="utf-8")
    (d / "plan.md").write_text(f"# 方案 {rid}\n\n单步。\n", encoding="utf-8")
    run([str(sb / "scripts" / "progress.py"), "register", rid, "--title", rid, "--goal", "恢复测试"], cwd=sb)
    tok = json.loads(run([str(sb / "scripts" / "integrations.py"), "approval", "issue", rid, "inputs",
                          "--approver", "human:tester", "--evidence", f"{rid}-E-FREEZE"], cwd=sb))["token"]
    run([str(sb / "scripts" / "draft_and_freeze.py"), "freeze-inputs", "-r", rid,
         "--approver", "human:tester", "--approval-evidence", f"{rid}-E-FREEZE", "--approval-token", tok], cwd=sb)
    tok2 = json.loads(run([str(sb / "scripts" / "integrations.py"), "approval", "issue", rid, "plan",
                           "--approver", "human:tester", "--evidence", f"{rid}-E-PLAN"], cwd=sb))["token"]
    run([str(sb / "scripts" / "draft_and_freeze.py"), "freeze-plan", "-r", rid,
         "--approver", "human:tester", "--approval-evidence", f"{rid}-E-PLAN", "--approval-token", tok2], cwd=sb)
    reg = json.loads((sb / "docs" / "registry.json").read_text(encoding="utf-8"))
    for r in reg["requests"]:
        if r["requestId"] == rid:
            r.update({"status": "ACTIVE", "stage": "FROZEN"})
    (sb / "docs" / "registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    run([str(sb / "scripts" / "receipt.py"), "verify", rid], cwd=sb)


def main():
    sb = sandbox()
    try:
        # 1. 多需求并发：REQ-A / REQ-B 同时登记、冻结、推进，账本互不污染
        setup_request(sb, "REQ-A")
        setup_request(sb, "REQ-B")
        for rid in ("REQ-A", "REQ-B"):
            run([str(sb / "scripts" / "advance.py"), "advance", rid, "--stage", "DEVELOPMENT", "--dri", "developer",
                 "--result", "PASS", "--files", f"worktrees/{rid}/impl.py", "--test", "pytest -> 2 passed",
                 "--risk", "无风险", "--next", "PM 并行分派 reviewer+qa", "--evidence", f"{rid}-E-DEV"], cwd=sb)
        reg = json.loads((sb / "docs" / "registry.json").read_text(encoding="utf-8"))
        assert len(reg["requests"]) == 2
        for rid in ("REQ-A", "REQ-B"):
            st = json.loads((sb / "orchestration" / f"state.{rid}.json").read_text(encoding="utf-8"))
            assert st["stage"] == "REVIEW" and st["requestId"] == rid
            run([str(sb / "scripts" / "receipt.py"), "verify", rid], cwd=sb)
        # 实施槽互斥：REQ-A 持锁时 REQ-B 申请被拒
        assert json.loads(run([str(sb / "scripts" / "integrations.py"), "slot", "acquire", "REQ-A"], cwd=sb))["status"] == "PASS"
        assert json.loads(run([str(sb / "scripts" / "integrations.py"), "slot", "acquire", "REQ-B"], cwd=sb, expect_ok=False))["status"] == "BLOCKED"
        run([str(sb / "scripts" / "integrations.py"), "slot", "release", "REQ-A"], cwd=sb)
        assert json.loads(run([str(sb / "scripts" / "integrations.py"), "slot", "acquire", "REQ-B"], cwd=sb))["status"] == "PASS"
        print("[RECOVERY] multi-request + slot isolation PASS")

        # 2. HALTED：连续 2 次相同失败签名触发挂起，禁止继续推进
        rid = "REQ-LOOP"
        setup_request(sb, rid)
        fail_args = ["--stage", "DEVELOPMENT", "--dri", "developer", "--result", "FAIL",
                     "--files", "worktrees/REQ-LOOP/impl.py", "--test", "AC-01 失败", "--risk", "实现缺陷",
                     "--next", "回 developer 修复", "--evidence"]
        run([str(sb / "scripts" / "advance.py"), "advance", rid] + fail_args + [f"{rid}-E-F1", "--why", "首次失败"], cwd=sb)
        # 第二次相同失败签名触发 HALTED（退出码 2 表示挂起而非脚本错误）
        run([str(sb / "scripts" / "advance.py"), "advance", rid] + fail_args + [f"{rid}-E-F2", "--why", "修复重试"], cwd=sb, expect_ok=False)
        st = json.loads((sb / "orchestration" / f"state.{rid}.json").read_text(encoding="utf-8"))
        assert st["status"] == "HALTED" and "LOOP_GUARD" in st["haltReason"]
        run([str(sb / "scripts" / "advance.py"), "advance", rid, "--stage", "DEVELOPMENT", "--dri", "developer",
             "--result", "PASS", "--files", "无", "--test", "pytest -> ok", "--risk", "无风险",
             "--next", "继续", "--evidence", f"{rid}-E-PASS"], cwd=sb, expect_ok=False)
        # HALTED 但日志合法：verify 仍 PASS（挂起不是断裂）
        run([str(sb / "scripts" / "receipt.py"), "verify", rid], cwd=sb)
        print("[RECOVERY] HALTED loop guard PASS")

        # 3. 跨会话恢复：丢失 registry 状态与 state 派生字段后，从日志重建
        st_path = sb / "orchestration" / f"state.REQ-A.json"
        state = json.loads(st_path.read_text(encoding="utf-8"))
        state["stage"] = "REQUIREMENT_SUBMIT"
        state["chain"] = []
        state["attempts"] = {}
        st_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        reg = json.loads((sb / "docs" / "registry.json").read_text(encoding="utf-8"))
        for r in reg["requests"]:
            if r["requestId"] == "REQ-A":
                r.update({"status": "DRAFT", "stage": "REQUIREMENT_SUBMIT", "progress": "0/11"})
        (sb / "docs" / "registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
        run([str(sb / "scripts" / "advance.py"), "sync", "REQ-A"], cwd=sb)
        rebuilt = json.loads(st_path.read_text(encoding="utf-8"))
        assert rebuilt["stage"] == "REVIEW" and len(rebuilt["chain"]) >= 3
        run([str(sb / "scripts" / "receipt.py"), "verify", "REQ-A"], cwd=sb)
        print("[RECOVERY] cross-session rebuild PASS")
        print("[TEST] ALL PASS")
    finally:
        shutil.rmtree(sb, ignore_errors=True)


if __name__ == "__main__":
    main()
