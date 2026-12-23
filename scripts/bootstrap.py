#!/usr/bin/env python3
"""新项目引入引导：复制编排骨架、清理演示数据、初始化空白 registry。

Usage:
  python3 scripts/bootstrap.py /path/to/new-project [--force]
  python3 scripts/bootstrap.py /path/to/new-project --dry-run

只复制编排相关文件，不碰目标项目的业务代码、git 历史或配置。
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPY_FILES = ["AGENTS.md", "README.md"]
COPY_DIRS = ["agents", ".agents", ".cursor/agents", "rules", "schemas", "scripts", "templates", "worktrees", "tests"]
COPY_MEMORY = ["docs/memory/project/PROJECT.md", "docs/memory/experience/LESSONS.md"]
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "*.lock", ".approval-secret", "slot.json", "slot.sqlite3")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", help="目标新项目根目录（必须已存在）")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的编排文件")
    parser.add_argument("--dry-run", action="store_true", help="仅列出将要复制的文件，不落盘")
    args = parser.parse_args()
    target = Path(args.target).expanduser().resolve()
    if not target.is_dir():
        print(f"[BOOTSTRAP] FAIL 目标目录不存在: {target}")
        return 1

    plan = []
    for rel in COPY_FILES:
        plan.append(("file", rel))
    for rel in COPY_DIRS:
        src = ROOT / rel
        if src.is_dir():
            for p in sorted(src.rglob("*")):
                if p.is_file() and not any(part in ("__pycache__", ".git") for part in p.parts):
                    plan.append(("dir", str(p.relative_to(ROOT))))
    for rel in COPY_MEMORY:
        if (ROOT / rel).exists():
            plan.append(("file", rel))

    conflicts = [rel for _, rel in plan if (target / rel).exists()]
    if conflicts and not args.force and not args.dry_run:
        print(f"[BOOTSTRAP] FAIL 目标已存在编排文件（用 --force 覆盖）: {', '.join(conflicts[:10])}"
              + (f" ... 共 {len(conflicts)} 项" if len(conflicts) > 10 else ""))
        return 1
    if args.dry_run:
        print(f"[BOOTSTRAP] DRY-RUN {target}: 将写入 {len(plan)} 个文件，冲突 {len(conflicts)} 项")
        for _, rel in plan:
            print("  ", rel)
        return 0

    for kind, rel in plan:
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)
    (target / "docs" / "registry.json").write_text(
        json.dumps({"version": 1, "requests": []}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for p in ["docs/snapshots", "orchestration/logs", "worktrees"]:
        (target / p).mkdir(parents=True, exist_ok=True)
    (target / "orchestration" / "logs" / ".gitkeep").write_text("", encoding="utf-8")
    (target / "worktrees" / ".gitkeep").write_text("", encoding="utf-8")
    shutil.copy2(ROOT / ".gitignore", target / ".gitignore") if not (target / ".gitignore").exists() else None
    print(f"[BOOTSTRAP] OK {target}: 已写入 {len(plan)} 个编排文件，初始化空白 registry 与运行时目录")
    print("[BOOTSTRAP] 下一步：修改 docs/memory/project/PROJECT.md 与 rules/integrations.json，"
          "再把 agents/pm.md 贴进主会话启动 PM")
    return 0


if __name__ == "__main__":
    sys.exit(main())
