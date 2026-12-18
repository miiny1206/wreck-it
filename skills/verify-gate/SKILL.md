---
name: verify-gate
description: The step between "code done" and merge, "ready for test" or "resolved". The agent that wrote a change never certifies it. A fresh verifier that never saw the implementation runs the machine proof at the exact commit, films the cases on the real system, and records a verdict that a script checks from qa.json (wreck-it). Merge needs the proof plus a smoke on a release build of the commit; Ready for Test needs the cases filmed on the build QA gets and a complete handoff. Use before merging a PR, resolving a ticket, handing a change to QA, or telling the user a change is ready ("merge it", "is it done", "send to QA", "ship it").
---

# Verify gate

The writer owns the change, never the verdict. A script decides, from `qa.json`, not an agent's
opinion: `V=~/.claude/skills/verify-gate/scripts/verdict.py`.

| Gate | What `verdict.py record --stage …` requires |
|---|---|
| `merge` | `proof.log` from `verdict.py prove` (a throwaway worktree of the commit, never your tree), exit 0; each bug's repro run by `prove` itself, red on base and green on head (read from the log, not from qa.json); a machine technique (or a reason for none) per ticket; every UI case evidenced by `grid.py` or `film.py` (`--build` naming the commit, made after the commit and after the passing `prove`) or `not filmed: <why>`; `changes` (area, root cause, fix, what a user notices) covering every ticket; each risk with severity, mitigation and evidence; a reason in `proof.skipped_tests` for a skipped, todo or `only` test in a changed test file; a Smoke case — **unless every ticket uses a `machine_only: true` level** (e.g. `fast`), which requires only machine proof and passes when the diff does not escalate to `levels.diff_needs` |
| `ready` | all of the above on a local release build of the commit made like QA's (`build.same_as`: env, runtime, release config; it never waits for an upload), or, with `ota_first`, on the OTA already out (`shipped` before the record, `build.ref` its id); `build.ships` (ota, binary, deploy, none) agreeing with the diff and the runtime fingerprint (fingerprint can be skipped on pure-JS diffs when `fingerprint.skip_js_only: true`), plus the handoff: scope fixed / not fixed, build (version, channel, bundle, commit), platforms, side defects with ticket ids, questions with owners, setup, hand tests with why, dependencies with status, text in the configured language. With team rules: each ticket's check level and checklist, a grid or a clip with `video_reason` per case, clips within `video_max_seconds`, at most `ready_limit.max` tickets waiting for QA. **A single `ready` PASS settles both `merge` and `ready`** — no separate `merge` round needed |
| move the ticket | the ready PASS plus `verdict.py shipped`: artifact_check on the OTA or binary QA installs, or the user's own words that it is up. No refilm. With `ota_first` the OTA was recorded before the PASS, so the ticket moves at once |

## Tiers (pick the lightest level that matches the diff)

- **Machine-only (`machine_only: true`, `fresh_verifier: false`, e.g. `fast`)**: lint, docs, tests, refactors, or pure-logic changes with no UI impact and no QA handoff. Machine proof only (`verdict.py prove` or CI); no device evidence, no Smoke, no separate verifier. Automatically blocked if the diff touches native, dependency, or `large_paths` files.
- **Light (`platforms: 1`, `fresh_verifier: false`, e.g. `small`)**: single-screen copy, color, spacing, or icon tweak. Machine proof + 1-platform screenshot grid + design check; one `record --stage ready` pass settles both merge and ready; no separate verifier needed.
- **Full (`medium`, `reopen`, `large`)**: logic flows, QA handoffs, or native/SDK/auth/payment/storage/push changes. Fresh verifier subagent, all configured platforms, full checklist, and handoff.

Hooks call `verdict.py check <sha> --for merge|resolve [--ticket X]`. A PASS on an earlier commit
still counts when nothing since touches the files of the fix.

## 1. Freeze

Commit and push the change. `build.commit` in `qa.json` is that SHA; `build.base` is where the
branch started. `prove` checks that commit out on its own, so an uncommitted fix or test is simply
not there: commit first.

## 2. Code review (opt-in), before anything is shot

Only for native code, payments, auth, data loss, or when the user asks: one fresh agent reads
`git diff base..head` with `scripts/code_review.py brief`, and its findings go into `bugs_found`
(fixed, or accepted with why). No review for copy, layout and small JS fixes.
It runs before the verifier shoots: a finding changes the commit, and evidence of the old commit is
worthless.

## 3. Verifier (fresh for Full tiers; direct for `fresh_verifier: false`)

For levels that require a fresh verifier (default, and always when the diff triggers `diff_needs`), use one subagent — never the writer. Its brief holds only: the ticket's raw text and attachments, the repo path with base and head SHAs, `qa.json` as the writer drafted it (cases with Expected, no results), how to run the real system (the project's run or control skill, the device tool), and this contract:

> Prove or break this change at <head SHA>. Read the ticket yourself and add any case the ticket
> asks for that `qa.json` misses; never drop or reword a case or its Expected. Run
> `verdict.py prove qa.json` first; if it fails, stop and report, shoot nothing. Then show every case with `grid.py` or `film.py` (wreck-it, Step 2), with the
> proxy and the crash watcher on for the whole run. Fill each result from your own run: Pass, Fail,
> `Pass, known risk` (with the risk) or `Pass after a fix`. A defect you can name that a user would
> hit makes the case Fail, even outside the ticket; put it in `bugs_found` or `side_defects`. If a
> load-bearing part could not run, say BLOCKED and why. Then `verdict.py record qa.json --stage
> <merge|ready> --verifier <your id>` and report what it printed. Do not push, merge, comment on
> tickets or write to shared data.

Never give it your diagnosis, your summary of the fix or your own test results.

A batch gets one verifier per area (cart, account, push), never one per ticket. One of them owns
the build, smoke and watchers.

## 4. Act on the verdict

- `PASS`: put `report.py mr qa.json [--ticket X]` in the merge request description (what changed and why, how it was
  tested, risks, report link and rollout), then merge (with `sha=` pinned). For the ticket: `record` prints the publish step. OTA: publish if
  the user said so, else ask. New binary: tell the user what to build and stop; nothing else waits on
  it. Once it is out, `verdict.py shipped`, then post the comment from `report.py` and move the ticket.
- `ISSUES`: the writer fixes, adds a test that fails without the fix, pushes; the verifier reruns
  `prove`, refilms only the cases the fix touches plus Smoke, and records again.
- Can't be verified: tell the user it is unverified. Only the user can skip the gate, in their own
  words: `verdict.py waive <sha> --quote "<their words>"`.

## Reply

The verdict line, the case table (case, result, iOS, Android, with links), and what is open before
release. Nothing about how hard it was.
