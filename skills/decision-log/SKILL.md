---
name: decision-log
description: Keep a reviewable decision trail for long, multi-phase or unattended work (several subagents, overnight runs, wreck-it, verify-gate, a fix the user will review after stepping away). One TSV row per decision (what, why, evidence, result), checked against the transcript at the end, then read by a fresh reviewer that writes the "Attention" section of the reply. Use for "log your decisions", "show me your work", "run it and report back", "let the agent handle it", or any run the user reviews later instead of watching.
---

# Decision log

So the user can trust a run they did not watch: every decision that shaped the work has a row, every
row points at proof, and a fresh reviewer tells the user where to look.

`D=~/.claude/skills/decision-log/scripts/dlog.py`

## The log

One TSV, columns `ts phase decision why evidence result`. Cells are single-line. Evidence is a
pointer, never prose: a commit SHA, `file:line`, a wire log / video / trace path, a ticket or PR id,
a URL. Result is the state after: `red on base, green on fix`, `reverted`, `BLOCKED: no device`, `open`.

```
python3 $D add <log> <phase> "<decision>" "<why>" "<evidence>" "<result>"
```

It stamps `ts` and writes the header on first use. Write rows the way you'd tell a teammate, plain
words (unslop applies).

Where: `decisions.tsv` in the run's work dir (the wreck-it test-session dir, the task's scratch dir).
With no work dir: `~/.claude/decisions/<YYYY-MM-DD>-<slug>.tsv`. Not committed unless the user asks.

Log decision points, not actions: a fork chosen and the option dropped, a unit finished with how it
was verified, a pivot or revert and what triggered it, a blocker, a subagent's result you accepted
or threw out (and what you checked before accepting it). Skip the self-evident.

Append-only. A wrong row gets a new row whose decision starts `supersedes <its ts>` (`<ts>#2` for
the second row with that ts); `check` then skips the old one. Never edit or delete.

A later run or a picked-up session that adds to an existing log starts with a row of phase `start`
whose evidence names this session id, after reading the last rows to see who wrote since.

## What a worker decides alone

Reversible decisions (an approach, a refactor, a test design, a local branch, a scratch file, data
in a test environment that it cleans up): decide, log the row, keep going. Don't stop to ask.

Irreversible or outward ones are never decided alone: merge, push to a shared branch, ticket status
or comment, a write to production or shared data, deleting data, sending or publishing anything. Log
the row with result `waiting for user`, and ask.

## Before handing back

1. **Evidence resolves:** `python3 $D check <log> --repo <repo>`. Fix every line it prints by adding
   a superseding row with a pointer that resolves.
2. **Log vs transcript:** read this session's transcript only,
   for Claude Code `~/.claude/projects/<cwd with / and . as ->/<session-id>.jsonl` (never glob other
   projects; they are private chats). Every row must match something that happened; a fork, pivot or abandoned
   approach that shaped the work but has no row is a gap, add it. Correct the log, not the story.
3. **Attention review by a fresh agent:** one fresh reviewer that did not do the work reads the log
   and the transcript path and returns flags, not a redo:
   - rows with weak or missing evidence;
   - verification claimed but not in the transcript (no live run, only typecheck, "looks right");
   - choices that look risky now: premature, scope creep, a symptom papered over, a test changed to pass;
   - anything the user would miss on a skim.

   Reviewer: a fresh subagent that did none of the work, on a different model when your harness offers
   one. That model errors or hasn't answered in 5 min: stop it and use a fresh subagent on your own
   model. Name the reviewer in the reply. Nobody could review: say the run is unreviewed and why.

## Reply

Every reply for a run with a log ends with:

```
Attention (reviewed by <reviewer agent id>)
- <flag, pointing at a row's ts or a transcript moment>
```

"No flags" is a valid list; "unreviewed: <why>" replaces it when the review could not run. Then the log path. `column -s$'\t' -t <log>` renders it in a terminal.

Other skills (wreck-it, verify-gate) send their trail here instead of inventing one.
