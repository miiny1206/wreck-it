---
name: verify-gate
description: The step between "code done" and merge, "ready for test" or "resolved". A verifier runs the proof at the exact commit, shows the cases on the real system and records a verdict that a script checks from qa.json (wreck-it). Use before merging a PR, resolving a ticket, handing a change to QA, or telling the user a change is ready ("merge it", "is it done", "send to QA", "ship it").
---

# Verify gate

`V=~/.claude/skills/verify-gate/scripts/verdict.py` decides from `qa.json`, not an agent's opinion.
`status` prints what a stage still needs; `-h` lists the commands.

| To | Needs |
|---|---|
| merge | a PASS from `record --stage merge` or `--stage ready` |
| move the ticket | a PASS from `record --stage ready`, plus `shipped` |

A PASS on an earlier commit counts while nothing since touches the files of the fix.

## Who verifies

By default a fresh agent that never saw the implementation. A level with `fresh_verifier: false` lets the writer
verify, and `machine_only: true` needs proof only. The gate refuses either when the diff needs a higher level.

For native code, payments, auth or data loss, or when the user asks, fresh agents first review the diff: one per
entry of `reviewers` in config.json, else one. Same brief (`scripts/code_review.py brief`), in parallel, none sees
another's answer; `record` joins them. Check each finding in the code yourself, also one only a single reviewer made.
Settle them before the final prove and shots: each fix is a new commit. A reviewer that does not answer is named as
missing; the others still count.

## The verifier's brief

Give it the ticket with attachments, the repo with base and head SHAs, `qa.json` without results or `changes`, how to
run the real system, and the contract below. Leave out your diagnosis, your summary of the fix and your test results.

> Prove or break this change at <head SHA>. Add any case the ticket asks for that `qa.json` misses; never drop or
> reword a case or its Expected. Run `verdict.py prove qa.json` first and stop if it fails. Then show every case on
> a release build of that SHA, with a crash watcher on. Fill each result from your own run. A defect a user would hit fails
> the case. One that is on base too does not block: write it in side_defects. What could not run is `BLOCKED: <why>`,
> never Pass; it holds the gate until a person takes it (`qa.hand_tests`). Then run `verdict.py record` and report what
> it printed. Do not push, merge, comment on tickets or write to shared data.

In a batch, use one verifier per area (cart, account, push), never one per ticket.

## After the verdict

- `PASS`: put `report.py mr qa.json` in the merge request and merge the verified SHA. When the build is out and
  `shipped` is recorded, post the comment and move the ticket. wreck-it's `references/shipping.md` says when to
  publish.
- `ISSUES`: the writer fixes it, with a test that fails without the fix when it is a bug. Then one full prove, new shots,
  and the same verifier records again.
- Cannot verify: say it is unverified. Only the user skips the gate: `waive <sha> --quote "<their words>"`.

Reply with the verdict line, the case table with links, and what is still open.
