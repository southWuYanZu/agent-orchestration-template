#!/usr/bin/env python3
"""端到端自测：在临时目录模拟一个新需求的冻结、回执、门禁与一致性校验。

Usage: python3 tests/test_scripts.py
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


def run(cmd, expect_ok=True, cwd=None):
    p = subprocess.run([sys.executable] + cmd, cwd=cwd or ROOT, capture_output=True, text=True)
    if expect_ok and p.returncode != 0:
        raise AssertionError(f"{' '.join(cmd)} -> {p.returncode}\n{p.stdout}\n{p.stderr}")
    if not expect_ok and p.returncode == 0:
        raise AssertionError(f"{' '.join(cmd)} expected FAIL but passed\n{p.stdout}")
    return p.stdout + p.stderr


def main():
    orig_registry = (ROOT / "docs" / "registry.json").read_text(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="orchestration-test-"))
    rid = "REQ-TEST"
    try:
        d = ROOT / "docs" / rid
        d.mkdir()
        (d / "requirement.md").write_text("# 测试需求\n\n目标：验证脚本闭环。\n", encoding="utf-8")
        (d / "acceptance.candidate.md").write_text(
            "# 验收标准 CANDIDATE\n\n## AC-01\n给定输入 A → 输出 B。\n", encoding="utf-8")
        (d / "plan.md").write_text("# 方案\n\n单步实现。\n", encoding="utf-8")
        reg = json.loads(orig_registry)
        if any(r["requestId"] == rid for r in reg["requests"]):
            reg["requests"] = [r for r in reg["requests"] if r["requestId"] != rid]
        reg["requests"].append({
            "requestId": rid, "title": "脚本自测", "goal": "验证闭环",
            "status": "DRAFT", "stage": "REQUIREMENT_SUBMIT", "progress": "0/11",
            "artifacts": {"state": f"orchestration/state.{rid}.json"}, "history": [],
        })
        (ROOT / "docs" / "registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log = ROOT / "orchestration" / "logs" / f"{rid}.jsonl"
        if log.exists():
            log.unlink()
        sp = ROOT / "orchestration" / f"state.{rid}.json"
        if sp.exists():
            sp.unlink()

        # G4: 本地 HMAC 审批凭证；无 token 或伪造 token 必须拒绝冻结
        assert not (d / "acceptance.md").exists()
        run([str(SCRIPTS / "draft_and_freeze.py"), "freeze-inputs", "-r", rid,
             "--approver", "human:tester", "--approval-evidence", f"{rid}-E-FREEZE"], expect_ok=False)
        tok = subprocess.check_output([sys.executable, str(SCRIPTS / "integrations.py"), "approval", "issue",
                                       rid, "inputs", "--approver", "human:tester", "--evidence", f"{rid}-E-FREEZE"], text=True)
        freeze_tok = json.loads(tok)["token"]
        run([str(SCRIPTS / "draft_and_freeze.py"), "freeze-inputs", "-r", rid,
             "--approver", "human:tester", "--approval-evidence", f"{rid}-E-FREEZE",
             "--approval-token", freeze_tok + "x"], expect_ok=False)
        out = run([str(SCRIPTS / "draft_and_freeze.py"), "freeze-inputs", "-r", rid,
                   "--approver", "human:tester", "--approval-evidence", f"{rid}-E-FREEZE",
                   "--approval-token", freeze_tok])
        assert "由 acceptance.candidate.md 生成" in out
        assert "CANDIDATE" not in (d / "acceptance.md").read_text(encoding="utf-8")
        run([str(SCRIPTS / "draft_and_freeze.py"), "check-inputs", "-r", rid])

        # P0-2: 缺少人类确认凭证必须拒绝冻结
        (d / "requirement.md").write_text("# 测试需求\n\n改过的描述\n", encoding="utf-8")
        run([str(SCRIPTS / "draft_and_freeze.py"), "freeze-plan", "-r", rid], expect_ok=False)
        (d / "requirement.md").write_text("# 测试需求\n\n目标：验证脚本闭环。\n", encoding="utf-8")

        plan_tok = json.loads(subprocess.check_output([sys.executable, str(SCRIPTS / "integrations.py"),
                                                       "approval", "issue", rid, "plan",
                                                       "--approver", "human:tester", "--evidence", f"{rid}-E-PLAN"], text=True))["token"]
        run([str(SCRIPTS / "draft_and_freeze.py"), "freeze-plan", "-r", rid,
             "--approver", "human:tester", "--approval-evidence", f"{rid}-E-PLAN",
             "--approval-token", plan_tok])
        run([str(SCRIPTS / "draft_and_freeze.py"), "check", "-r", rid])

        # P0-4 / P1-2: 五字段回执校验、DRI 校验、evidenceId 唯一性、反循环
        run([str(SCRIPTS / "receipt.py"), "append", rid, "--stage", "REVIEW", "--dri", "code-reviewer",
             "--result", "PASS", "--files", "无", "--test", "diff 检查通过",
             "--risk", "无风险", "--next", "等待 QA", "--evidence", f"{rid}-E-REVIEW"])
        run([str(SCRIPTS / "receipt.py"), "append", rid, "--stage", "QA", "--dri", "qa",
             "--result", "PASS", "--files", "无", "--test", "AC-01 通过",
             "--risk", "无风险", "--next", "交 gatekeeper", "--evidence", f"{rid}-E-QA"])
        run([str(SCRIPTS / "receipt.py"), "append", rid, "--stage", "QA", "--dri", "developer",
             "--result", "PASS", "--files", "无", "--test", "越权 DRI",
             "--risk", "无风险", "--next", "交 gatekeeper", "--evidence", f"{rid}-E-BAD"], expect_ok=False)
        run([str(SCRIPTS / "receipt.py"), "append", rid, "--stage", "QA", "--dri", "qa",
             "--result", "PASS", "--files", "无", "--test", "重复 evidenceId",
             "--risk", "无风险", "--next", "交 gatekeeper", "--evidence", f"{rid}-E-QA"], expect_ok=False)
        run([str(SCRIPTS / "receipt.py"), "validate", rid])

        # G2: advance.py 统一推进（校验契约 + 写日志 + 派生 state/registry + 快照）
        adv = [str(SCRIPTS / "advance.py"), "advance", rid, "--stage", "DEVELOPMENT", "--dri", "developer",
               "--result", "PASS", "--files", "worktrees/REQ-TEST/impl.py", "--test", "pytest -> 4 passed",
               "--risk", "无风险", "--next", "PM 并行分派 reviewer+qa", "--evidence", f"{rid}-E-DEV"]
        run([str(SCRIPTS / "advance.py"), "advance", rid, "--stage", "QA", "--dri", "developer",
             "--result", "PASS", "--files", "无", "--test", "越权 DRI", "--risk", "无风险",
             "--next", "继续", "--evidence", f"{rid}-E-BAD2"], expect_ok=False)
        out = run(adv)
        assert "-> REVIEW / code-reviewer [ACTIVE]" in out
        st = json.loads((ROOT / "orchestration" / f"state.{rid}.json").read_text(encoding="utf-8"))
        assert st["stage"] == "REVIEW" and st["dri"] == "code-reviewer"
        assert any(c["evidenceId"] == f"{rid}-E-DEV" for c in st["chain"])
        assert any(r["requestId"] == rid and r["stage"] == "REVIEW"
                   for r in json.loads((ROOT / "docs" / "registry.json").read_text(encoding="utf-8"))["requests"])
        assert list((ROOT / "docs" / "snapshots" / rid).glob("*.json"))
        run([str(SCRIPTS / "receipt.py"), "verify", rid])

        # 登记表与 state 阶段同步后再做一致性校验
        reg = json.loads((ROOT / "docs" / "registry.json").read_text(encoding="utf-8"))
        entry = next(r for r in reg["requests"] if r["requestId"] == rid)
        entry.update({"status": "ACTIVE", "stage": st["stage"], "dri": st["dri"]})
        (ROOT / "docs" / "registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        run([str(SCRIPTS / "receipt.py"), "verify", rid])

        # P0-3: gate 缺少真实回执 / 版本绑定时必须 FAIL，齐全时 PASS
        run([str(SCRIPTS / "draft_and_freeze.py"), "gate", "-r", rid,
             "--review", "PASS", "--qa", "PASS", "--commit", "feat(test): add flow"], expect_ok=False)
        hashes = json.loads((d / "hashes.json").read_text(encoding="utf-8"))["hashes"]
        body = f"{rid} " + " ".join(hashes.values())
        out = run([str(SCRIPTS / "draft_and_freeze.py"), "gate", "-r", rid,
                   "--review", "PASS", "--qa", "PASS", "--commit", "feat(test): add flow",
                   "--commit-body", body])
        assert "RESULT: PASS" in out
        run([str(SCRIPTS / "receipt.py"), "verify", rid])

        # G3: 输入白名单 + 实施槽 acquire/heartbeat/release/sweep
        qa_input = json.loads(run([str(SCRIPTS / "advance.py"), "input", rid, "--stage", "QA"]))
        assert "docs/REQ-TEST/acceptance.md" in qa_input["read"] and "worktrees/**" in qa_input["forbid"]
        sl = json.loads(run([str(SCRIPTS / "integrations.py"), "slot", "acquire", rid]))
        assert sl["status"] == "PASS"
        run([str(SCRIPTS / "integrations.py"), "slot", "acquire", "REQ-OTHER"], expect_ok=False)
        assert json.loads(run([str(SCRIPTS / "integrations.py"), "slot", "heartbeat", rid]))["status"] == "PASS"
        assert json.loads(run([str(SCRIPTS / "integrations.py"), "slot", "release", rid]))["status"] == "PASS"

        # G7: 自主开关 + 阶段交接包（需求方输出 → 开发方导入）
        run([str(SCRIPTS / "switches.py"), "set", "--profile", "requirements"], cwd=ROOT)
        assert "requirements" in run([str(SCRIPTS / "switches.py"), "show"], cwd=ROOT)
        run([str(SCRIPTS / "switches.py"), "check", rid, "--stage", "DEVELOPMENT"], cwd=ROOT, expect_ok=False)
        run([str(SCRIPTS / "advance.py"), "advance", rid, "--stage", "DEVELOPMENT", "--dri", "developer",
             "--result", "PASS", "--files", "无", "--test", "x", "--risk", "无风险", "--next", "y",
             "--evidence", f"{rid}-E-BLOCKED"], cwd=ROOT, expect_ok=False)
        bundle = ROOT / "docs" / "snapshots" / "_test_bundle"
        pkg = bundle / f"{rid}-requirements.json"
        out = run([str(SCRIPTS / "switches.py"), "export", rid, "--out", str(pkg), "--bundle", str(bundle)], cwd=ROOT)
        assert "profile=requirements" in out
        assert (bundle / "docs" / rid / "acceptance.md").exists()
        # 模拟下游空白工作区导入（复制三份冻结文档到 bundle 中）
        shutil.copy2(ROOT / "docs" / rid / "plan.md", bundle / "docs" / rid / "plan.md")
        shutil.rmtree(ROOT / "docs" / rid)
        run([str(SCRIPTS / "switches.py"), "import", str(pkg), "--bundle", str(bundle), "--register"], cwd=ROOT)
        run([str(SCRIPTS / "switches.py"), "verify-import", rid], cwd=ROOT)
        run([str(SCRIPTS / "switches.py"), "set", "--profile", "development"], cwd=ROOT)
        run([str(SCRIPTS / "switches.py"), "check", rid, "--stage", "DEVELOPMENT"], cwd=ROOT)
        run([str(SCRIPTS / "receipt.py"), "verify", rid], cwd=ROOT)

        # P0-4: 新需求缺失 state 时不得误用 REQ-001 状态
        out = run([str(SCRIPTS / "progress.py"), "show", "REQ-999"], expect_ok=False)
        assert "不得借用其他需求" in out

        # 一致性校验：篡改冻结文档后必须 FAIL
        (d / "plan.md").write_text("# 方案\n\n被篡改\n", encoding="utf-8")
        run([str(SCRIPTS / "receipt.py"), "verify", rid], expect_ok=False)
        print("[TEST] ALL PASS")
    finally:
        (ROOT / "docs" / "registry.json").write_text(orig_registry, encoding="utf-8")
        for p in [ROOT / "docs" / rid,
                  ROOT / "docs" / "snapshots" / rid,
                  ROOT / "orchestration" / "slot.json",
                  ROOT / "orchestration" / "logs" / f"{rid}.jsonl",
                  ROOT / "orchestration" / f"state.{rid}.json"]:
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            elif p.exists():
                p.unlink()
        run([str(SCRIPTS / "switches.py"), "set", "--profile", "full"], cwd=ROOT)
        for p in [ROOT / "rules" / "switches.local.json", ROOT / "docs" / "snapshots" / "_test_bundle"]:
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            elif p.exists():
                p.unlink()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
