#!/usr/bin/env python3
"""PreToolUse hook: a merge goes through only when `verdict.py check` passes for the commit that is merged.

It reads the hook's JSON on stdin and looks at merge calls only: `gh pr merge 12`, `glab mr merge 12`, a PUT to
.../merge_requests/12/merge or .../pulls/12/merge, or a tool named *pull_request_merge. The commit comes from the
remote (`git ls-remote`), so no token is needed. Only repos named in config.json are guarded:

  "guard_merge": ["group/repo"]

settings.json: {"hooks": {"PreToolUse": [{"matcher": "Bash|mcp__.*", "hooks": [{"type": "command",
  "command": "python3 ~/.claude/skills/verify-gate/scripts/guard.py", "timeout": 30}]}]}}

A user who wants the merge anyway says so: `verdict.py waive <sha> --quote "<their words>"`.
"""
import json
import os
import re
import subprocess
import sys

VERDICT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "verdict.py")
CLI = re.compile(r"\b(?:gh\s+pr|glab\s+mr)\s+merge\b([^\n;&|]*)")
API = re.compile(r"(?:merge_requests|pulls)/([^/\s\"']+)/merge(?![\w-])")


def merges(tool, given):
    """The numbers this call merges ('' = the current branch, '?' = a number that can not be read), [] when none."""
    if tool.endswith("pull_request_merge"):
        text = json.dumps(given)
        m = re.search(r"(?:merge_requests|pull)/(\d+)", text) or re.search(r'"(?:number|iid|pullNumber|pull_number)":\s*"?(\d+)', text)
        return [m.group(1) if m else "?"]
    text = given.get("command") if tool == "Bash" else json.dumps(given)
    text = text or ""
    out = []
    for m in CLI.finditer(text):
        n = re.search(r"(?:^|\s|/)(\d+)(?=\s|$)", m.group(1))
        out.append(n.group(1) if n else "?" if "$" in m.group(1) else "")
    if re.search(r"\bPUT\b", text):
        out += [n if n.isdigit() else "?" for n in API.findall(text)]
    return list(dict.fromkeys(out))


def run(*a, cwd=None):
    r = subprocess.run(a, cwd=cwd, capture_output=True, text=True, timeout=20)
    return r.stdout.strip() if r.returncode == 0 else ""


def deny(why):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": why}}))
    sys.exit(0)


def main():
    call = json.load(sys.stdin)
    found = merges(call.get("tool_name", ""), call.get("tool_input") or {})
    if not found:
        return
    try:
        guarded = json.load(open(os.path.expanduser("~/.config/wreck-it/config.json"))).get("guard_merge") or []
    except (OSError, ValueError):
        return
    cwd = call.get("cwd") or os.getcwd()
    origin = re.sub(r"\.git$", "", run("git", "remote", "get-url", "origin", cwd=cwd))
    if not any(origin.endswith((":" + g, "/" + g)) for g in guarded):
        return
    for n in found:
        if n == "?":
            deny("the gate can not see which merge request this merges: write its number in the command, one merge per command")
        ref = [f"refs/merge-requests/{n}/head", f"refs/pull/{n}/head"]
        sha = run("git", "ls-remote", "origin", *ref, cwd=cwd).split("\t")[0] if n else run("git", "rev-parse", "HEAD", cwd=cwd)
        if not sha:
            deny(f"the gate can not read the commit of merge request {n} from origin")
        run("git", "fetch", "-q", "origin", sha, cwd=cwd)  # check compares it with commits that passed before
        r = subprocess.run([sys.executable, VERDICT, "check", sha, "--for", "merge"], cwd=cwd, capture_output=True, text=True)
        if r.returncode:
            deny(f"{(r.stdout or r.stderr).strip()[-300:]}. Run `verdict.py status qa.json --stage merge` for what is missing. "
                 "Only the user can skip the gate: `verdict.py waive`")


if __name__ == "__main__":
    main()
