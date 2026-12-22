#!/usr/bin/env python3
"""SessionStart(compact) hook: re-inject unfinished wreck-it checklists.

Compaction keeps only a summary, which may claim charters are done when the checklist
in plan.md says otherwise. Stdout of a SessionStart hook is added to the context, so
this prints the open items of any recent plan for the current repo.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SESSIONS_ROOT = Path.home() / ".claude" / "test-sessions"
MAX_AGE_DAYS = 7
MAX_OPEN_LINES = 40


def repo_name(cwd: str) -> str:
    try:
        top = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
        return os.path.basename(top)
    except (subprocess.SubprocessError, OSError):
        return os.path.basename(cwd)


def progress_block(lines: list[str]) -> list[str]:
    out, inside = [], False
    for line in lines:
        if line.startswith("#"):
            inside = line.strip().lstrip("#").strip() == "Progress"
            continue
        if inside and line.strip():
            out.append(line.rstrip())
    return out


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        payload = {}
    cwd = payload.get("cwd") or os.getcwd()

    repo_dir = SESSIONS_ROOT / repo_name(cwd)
    if not repo_dir.is_dir():
        return

    cutoff = time.time() - MAX_AGE_DAYS * 86400
    plans = sorted(
        (p for p in repo_dir.glob("*/plan.md") if p.stat().st_mtime >= cutoff),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    reports = []
    verdict = Path.home() / ".claude/skills/verify-gate/scripts/verdict.py"
    for qa in sorted((p for p in repo_dir.glob("*/qa.json") if p.stat().st_mtime >= cutoff),
                     key=lambda p: p.stat().st_mtime, reverse=True):
        r = subprocess.run(["python3", str(verdict), "status", str(qa)], capture_output=True, text=True, timeout=20)
        if r.returncode:
            missing = r.stdout.strip().splitlines()[:MAX_OPEN_LINES]
            reports.append("\n".join([f"Session: {qa}", "Still missing (verdict.py status):", *missing]))
    plans = [p for p in plans if not (p.parent / "qa.json").exists()]
    for plan in plans:
        lines = plan.read_text(encoding="utf-8").splitlines()
        open_items = [l.rstrip() for l in lines if l.lstrip().startswith("- [ ]")]
        if not open_items:
            continue
        shown = open_items[:MAX_OPEN_LINES]
        more = len(open_items) - len(shown)
        reports.append(
            "\n".join(
                [f"Plan: {plan}", *progress_block(lines), "Open items:", *shown]
                + ([f"... and {more} more"] if more > 0 else [])
            )
        )

    if not reports:
        return

    print(
        "[wreck-it] Unfinished test session(s) for this repo. Context was just "
        "compacted: qa.json (or plan.md for a hunt) is the source of truth, not the summary. "
        "Before any further testing, follow 'Resuming' in the wreck-it skill's references/batch.md.\n"
    )
    print("\n\n".join(reports))


if __name__ == "__main__":
    main()
