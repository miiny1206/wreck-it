#!/usr/bin/env python3
"""Code-review lane of the verify gate: a fresh agent that did not write the change reads the diff.

  code_review.py brief  <repo> <base> <head> "<what the ticket needs>"   prints the reviewer's brief
  code_review.py record <repo> <base> <head> <out-dir> <reviewer>        reads the reviewer's answer from its own
                                                                          transcript, writes <out-dir>/review-<head12>.json

<reviewer> is a Claude Code subagent id (Agent tool), a Codex session id, or the path to a session transcript
(.jsonl) under ~/.claude/projects, ~/.codex/sessions or a directory in $WRECKIT_TRANSCRIPT_ROOTS (colon-separated,
for other agent harnesses that write JSONL transcripts). The answer is read from the transcript, so nobody
retypes it. verdict.py does not ask for a review: who needs one is in the verify-gate skill.
"""
import glob
import hashlib
import json
import os
import re
import subprocess
import sys

MAX_KB = 512
SEVERITIES = ("critical", "high", "medium", "low")


def git(repo, *a):
    return subprocess.check_output(["git", "-C", repo, *a], text=True)


def changed_files(repo, base, head):
    """Files the reviewer must read, and the ones left out (deleted, binary, over MAX_KB) with why."""
    need, skip = [], {}
    for row in git(repo, "diff", "--numstat", "--no-renames", f"{base}..{head}").splitlines():
        add, dele, path = row.split("\t", 2)
        if add == "-":
            skip[path] = "binary"
            continue
        try:
            size = int(git(repo, "cat-file", "-s", f"{head}:{path}").strip())
        except subprocess.CalledProcessError:
            skip[path] = "deleted"
            continue
        if size > MAX_KB * 1024:
            skip[path] = f"over {MAX_KB} KB"
        else:
            need.append(path)
    return need, skip


def json_block(text):
    """The last ```json block holding a review object, and its sha256."""
    for m in reversed(list(re.finditer(r"```json\s*\n(.*?)\n```", text, re.S))):
        try:
            d = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and "comments" in d:
            return d, hashlib.sha256(m.group(1).encode()).hexdigest()
    return None, None


def transcript_roots():
    extra = [r for r in os.environ.get("WRECKIT_TRANSCRIPT_ROOTS", "").split(":") if r]
    return [os.path.realpath(os.path.expanduser(r)) for r in ["~/.claude/projects/", "~/.codex/sessions/", *extra]]


def transcript_path(agent):
    """An agent's own session transcript: a .jsonl path under a known root, a Claude subagent id or a Codex
    session id. Never a file made for the occasion elsewhere. None when not found."""
    v = os.path.expanduser(agent)
    if os.path.isfile(v) and v.endswith(".jsonl") and any(os.path.realpath(v).startswith(r) for r in transcript_roots()):
        return v
    aid = agent.removeprefix("agent-")
    if not re.fullmatch(r"[\w.-]{6,}", aid):
        return None
    pats = [f"~/.claude/projects/*/*/subagents/agent-{aid}.jsonl", f"~/.codex/sessions/**/*{aid}*.jsonl"]
    pats += [os.path.join(r, f"**/*{aid}*.jsonl") for r in transcript_roots()[2:]]
    for pat in pats:
        hits = glob.glob(os.path.expanduser(pat), recursive=True)
        if hits:
            return hits[0]
    return None


def assistant_texts(agent):
    """[(message id, text)] the agent wrote, and a label naming the transcript and the model.
    Reads Claude Code lines ({type: assistant, message: {content: [...]}}) and Codex lines
    ({payload: {type: message, role: assistant, content: [...]}})."""
    p = transcript_path(agent)
    if not p:
        sys.exit(f"no transcript for {agent!r}: pass the subagent id, the Codex session id or a transcript path")
    out, model = [], None
    for i, line in enumerate(open(p, errors="ignore")):
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = d.get("message") or d.get("payload") or {}
        if not isinstance(msg, dict):
            continue
        if d.get("type") == "assistant" or msg.get("role") == "assistant":
            c = msg.get("content")
            text = c if isinstance(c, str) else "".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
            if text:
                out.append((d.get("uuid") or str(i), text))
            model = msg.get("model") or model
    return out, f"{p} ({model or 'model unknown'})"


def verify_review(agent, message_id=None, digest=None):
    """The reviewer's transcript still holds the same review. Returns (review, message id, digest, label)."""
    texts, label = assistant_texts(agent)
    for mid, text in reversed(texts):
        if message_id and mid != message_id:
            continue
        d, h = json_block(text)
        if d is not None:
            if digest and h != digest:
                sys.exit("the review in the transcript no longer matches the review file")
            return d, mid, h, label
    sys.exit(f"the reviewer's answer has no ```json review block ({label})")


BRIEF = """You are a code reviewer. You did not write this change. Review it read-only: do not edit files, commit, push,
comment anywhere or run the app. Use git and file reads only.

Repo: {repo}
Diff to review: git -C {repo} diff {base}..{head}
What the change must do (the ticket, in one line): {ctx}

Read the whole diff, then the code around each change (callers, the types and data it touches) as far as you
need to judge it. Look for: behaviour the ticket needs that the code gets wrong; bugs a user would hit (wrong
data, crashes, lost input, races, error paths that swallow or mislead); security (authz, injection, secrets);
regressions in code that calls what changed. Ignore style and naming. Only report what you can point at in the
code; say how it fails.

Files you must read and list in files_reviewed (each one, even if you have no comment on it):
{files}

End your answer with exactly one fenced ```json block, nothing after it:
{{"base": "{base}", "head": "{head}", "files_reviewed": ["<path>", ...],
 "comments": [{{"severity": "critical|high|medium|low", "path": "<path>", "line": <int>, "title": "<one line>",
               "body": "<what goes wrong, for whom, and why>"}}]}}
critical/high = a user or the business is hurt if this merges; medium = real but limited; low = minor.
An empty comments list is a valid answer.
"""


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("brief", "record"):
        sys.exit(__doc__)
    cmd, args = sys.argv[1], sys.argv[2:]
    repo = os.path.abspath(os.path.expanduser(args[0]))
    base = git(repo, "rev-parse", "--verify", args[1] + "^{commit}").strip()
    head = git(repo, "rev-parse", "--verify", args[2] + "^{commit}").strip()
    need, skip = changed_files(repo, base, head)
    if cmd == "brief":
        files = "\n".join(f"- {p}" for p in need) or "- (none)"
        print(BRIEF.format(repo=repo, base=base, head=head, ctx=args[3] if len(args) > 3 else "", files=files))
        print("Left out (binary, deleted or over 512 KB): " + (", ".join(f"{p} ({w})" for p, w in skip.items()) or "none"))
        return
    out, reviewer = os.path.expanduser(args[3]), args[4]
    d, mid, h, label = verify_review(reviewer)
    if d.get("head") != head or d.get("base") != base:
        sys.exit(f"the reviewer reviewed {str(d.get('base'))[:10]}..{str(d.get('head'))[:10]}, not {base[:10]}..{head[:10]}")
    seen = set(d.get("files_reviewed") or [])
    missing = [p for p in need if p not in seen]
    bad = [c for c in d.get("comments") or [] if str(c.get("severity", "")).lower() not in SEVERITIES or not c.get("path")]
    if bad:
        sys.exit(f"{len(bad)} comment(s) without a path or a known severity: {bad[:2]}")
    os.makedirs(out, exist_ok=True)
    f = os.path.join(out, f"review-{head[:12]}.json")
    rec = {"reviewer": reviewer, "reviewer_source": label, "message_id": mid, "review_sha256": h,
           "base": base, "head": head, "files_required": need, "files_skipped": skip, "files_missing": missing,
           "comments": d.get("comments") or []}
    json.dump(rec, open(f, "w"), indent=1)
    n = {}
    for c in rec["comments"]:
        n[c["severity"].lower()] = n.get(c["severity"].lower(), 0) + 1
    print(f"review {head[:12]}: {len(rec['comments'])} findings " + " ".join(f"{k}={v}" for k, v in sorted(n.items()))
          + f", {len(need) - len(missing)}/{len(need)} files reviewed -> {f}")
    if missing:
        sys.exit(f"the reviewer did not read {len(missing)} file(s): {missing[:8]}. Run it again on those; verdict.py refuses a PASS until then.")


if __name__ == "__main__":
    main()
