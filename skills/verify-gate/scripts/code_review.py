#!/usr/bin/env python3
"""Code-review lane of the verify gate: a fresh agent that did not write the change reads the diff.

  code_review.py brief  <repo> <base> <head> "<what the ticket needs>"   prints the reviewer's brief
  code_review.py record <repo> <base> <head> <out-dir> <reviewer>...     reads each reviewer's answer from its own
                                                                          transcript, writes <out-dir>/review-<head12>.json
A council is several reviewers with the same brief, each on another model (config.json `reviewers`). `record` puts
their findings in one list: a finding two of them made is one entry, `by` says who made it.

<reviewer> is a Claude Code subagent id (Agent tool), a Codex session id, or the path to a session transcript
(.jsonl) under ~/.claude/projects, ~/.codex/sessions or a directory in $WRECKIT_TRANSCRIPT_ROOTS (colon-separated,
for other agent harnesses that write JSONL transcripts). For an agent without a transcript of its own:
<name>=<file with its whole answer>, recorded as handed over by the caller. A transcript answer is read from the transcript, so nobody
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
    name, _, answer = agent.partition("=")
    if answer and os.path.isfile(os.path.expanduser(answer)):
        d, h = json_block(open(os.path.expanduser(answer), errors="ignore").read())
        if d is None:
            sys.exit(f"{answer} has no ```json review block")
        return d, None, h, f"{answer} (handed over by the caller for {name})"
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


def config_reviewers():
    try:
        return json.load(open(os.path.expanduser("~/.config/wreck-it/config.json"))).get("reviewers") or []
    except (OSError, ValueError):
        return []


def merged(reviews, near=5):
    """One list from every reviewer's comments, worst first. The same file within `near` lines by another reviewer is
    the same place: one entry with both texts and the higher severity, so nobody settles it twice."""
    out = []
    for name, comments in reviews:
        mine = []
        for c in comments:
            c = {**c, "severity": str(c["severity"]).lower()}
            line = c.get("line") if isinstance(c.get("line"), int) else None
            twin = next((o for o in out if line is not None and o["path"] == c["path"] and isinstance(o.get("line"), int)
                         and abs(o["line"] - line) <= near and name not in o["by"]), None)
            if twin:
                twin["by"].append(name)
                twin["also"] = twin.get("also", []) + [{k: c.get(k) for k in ("severity", "line", "title", "body")}]
                twin["severity"] = min(twin["severity"], c["severity"], key=SEVERITIES.index)
            else:
                mine.append({**c, "by": [name]})
        out += mine
    return sorted(out, key=lambda c: SEVERITIES.index(c["severity"]))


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
        who = config_reviewers()
        if who:
            print("\nReviewers (not part of the brief), one fresh agent each, none sees another's answer:\n"
                  + "\n".join(f"- {x}" for x in who))
        return
    out, reviews, missing_by = os.path.expanduser(args[3]), [], {}
    if len(args) < 5:
        sys.exit("record needs at least one reviewer")
    for reviewer in args[4:]:
        d, mid, h, label = verify_review(reviewer)
        name = reviewer.partition("=")[0] if "=" in reviewer else reviewer
        if d.get("head") != head or d.get("base") != base:
            sys.exit(f"{name} reviewed {str(d.get('base'))[:10]}..{str(d.get('head'))[:10]}, not {base[:10]}..{head[:10]}")
        comments = d.get("comments") or []
        bad = [c for c in comments if str(c.get("severity", "")).lower() not in SEVERITIES or not c.get("path")]
        if bad:
            sys.exit(f"{name}: {len(bad)} comment(s) without a path or a known severity: {bad[:2]}")
        seen = set(d.get("files_reviewed") or [])
        missing_by[name] = [p for p in need if p not in seen]
        reviews.append({"reviewer": name, "reviewer_source": label, "message_id": mid, "review_sha256": h,
                        "files_missing": missing_by[name], "comments": comments})
    if len(missing_by) < len(reviews):
        sys.exit("two reviewers have the same name")
    os.makedirs(out, exist_ok=True)
    f = os.path.join(out, f"review-{head[:12]}.json")
    found = merged([(r["reviewer"], r["comments"]) for r in reviews])
    json.dump({"base": base, "head": head, "files_required": need, "files_skipped": skip, "comments": found,
               "reviews": reviews}, open(f, "w"), indent=1, ensure_ascii=False)
    n = {}
    for c in found:
        n[c["severity"]] = n.get(c["severity"], 0) + 1
    print(f"review {head[:12]}: {len(found)} findings " + " ".join(f"{k}={n[k]}" for k in SEVERITIES if k in n)
          + (f", {sum(len(c['by']) > 1 for c in found)} made by more than one reviewer" if len(reviews) > 1 else "") + f" -> {f}")
    for c in found:
        print(f"- {c['severity']} {c['path']}:{c.get('line', '?')} {c.get('title', '')} [{', '.join(c['by'])}]")
    short = {k: v for k, v in missing_by.items() if v}
    if short:
        sys.exit("not every file was read, ask again for those: " + "; ".join(f"{k}: {', '.join(v[:8])}" for k, v in short.items()))


if __name__ == "__main__":
    main()
