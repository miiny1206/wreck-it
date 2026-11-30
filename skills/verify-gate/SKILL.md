---
name: verify-gate
description: The step between "code done" and merge, "resolved" or "ready for QA". A local run at the exact commit gates merge and publish; a release run on what QA gets (OTA, binary or deploy, picked from the diff) gates resolving the ticket. The agent that wrote a change never certifies it. A fresh verifier that never saw the implementation proves it on the real system and records a verdict that a script checks. Use before merging a PR, resolving a ticket, handing a change to QA, or telling the user a change is ready ("merge it", "is it done", "send to QA", "ship it").
---

# Verify gate

The writer owns the change, never the verdict. Nothing merges and no ticket moves to resolved or QA until a
verifier that did not write the code has proven it at the commit that lands.

`verdict.py` enforces the rules below, so a PASS that skips one is refused, not just frowned at. Verdicts live
in `~/.claude/verdicts/<sha>.json`, append-only.

## 1. Freeze what is being verified

- Commit everything and push the branch. The verdict is for one SHA: `git rev-parse HEAD`.
- Note the base the change lands on: `git merge-base HEAD origin/<target>`.

## 2. Code review, in parallel with the live verifier

A fresh subagent that neither wrote the change nor verifies it reads the diff (wreck-it change flow, step 4).
Start it and the verifier (step 3) together, both in the background. Waiting for the review first doubles the
wall-clock time, and a finding after the run only costs a delta re-verify (step 5).

```
C=~/.claude/skills/verify-gate/scripts/code_review.py
python3 $C brief <repo> <base sha> <head sha> "<what the ticket needs, one line>"   # the reviewer's prompt
python3 $C record <repo> <base sha> <head sha> <test-session dir> <reviewer agent id>
```

Pass the brief unchanged as the reviewer's prompt, with `tc.md` attached. `record` reads the answer from the
reviewer's own transcript (Claude Code subagent, Codex session, or any JSONL transcript under
`$WRECKIT_TRANSCRIPT_ROOTS`), never from text you paste. It checks the review names this base and head and lists
every changed file (binary, deleted and >512 KB files are left out and recorded), then writes
`review-<head12>.json`.

Fix every `critical` and `high` (new commit, new review), or dismiss one you can show is wrong with
`--dismiss "<path>:<line> <why>"` at step 4. A finding left unfixed becomes a `tc.md` row run on head. Medium and
low go in the reply.

The reviewer reads code only and never replaces the live verifier. The verifier never sees its findings.

## 3. Spawn one fresh verifier

One subagent, not you. Its brief contains only:

- the ticket's raw text (description, comments, attachment paths) as the reporter wrote it;
- the repo path, the base SHA and the head SHA;
- how to run the real system: the project's run or control skill, the device tool (agent-device, Maestro,
  Playwright), the e2e harness for the Repro and smoke tests. Tell it to use those commands, not to build a
  harness of its own;
- the ticket lane rules for the TC table (wreck-it `SKILL.md`, "Ticket lane", R1 to R3) as text, each
  ticket's `## Rules` line, and the `tc.md` from change-flow steps 1 and 2 (rows without results);
- this contract, verbatim.

> Prove or break this change at <head SHA> on the real system. Restate in your own words what the ticket
> needs, then check that against the reporter's real data before trusting it. Before running, copy the given
> `tc.md` into your evidence dir and add every row the ticket lane rules need that it misses; never drop or
> reword a row. The rules: QA, Repro (Fail at <base SHA>, Pass at <head SHA>), Port for a port ticket, Impact
> (`rg -uu` the changed symbols), Edge, Crash, Perf, Security, Regression, Build (version screen recorded per
> platform) and User (at least one goal-based journey from a real entry point, starting with a cold start,
> judged by what a user sees). Add one row per fix the ticket or PR description claims. Run
> `~/.claude/skills/wreck-it/scripts/visual_watch.py` on every launch, transition and animation recording.
> Run the table once. Keep the crash watcher and the proxy on for the whole run, and take crash, perf and
> security from them, not from extra runs. Fill each cell from your own run with Pass, Fail, or N/A plus a
> reason, and give each Pass its own evidence file. Mock data, another agent's rerun, and "red on base, shown
> from source" are not runs. Then write `risk.md` from `git diff <base SHA>..<head SHA>` and your run (ticket
> lane R5, every label, `none` when empty).
> Run the load-bearing behaviour live (UI and the request on the wire) in every app or variant the diff
> touches, and show your check goes red on the base SHA. Read QA's Expected as a rule (every error, every
> entry point, every locale) and list the cases it covers. A case inside the rule that fails here is a Fail,
> whatever the base does. A defect outside every rule goes in a separate list, with where and how to see it;
> never drop it. If you name a defect a user would hit, even one you call a design limit or out of scope,
> the verdict is `ISSUES`. If a load-bearing part could not be run, it is `BLOCKED`, not `PASS`.
> Report `PASS`, `ISSUES` (every issue you can prove, each with steps, what happened, what should happen) or
> `BLOCKED` (what stopped you). List evidence paths (wire log, video, trace, test output). Write your checks
> into one script, `recheck.sh` in your evidence dir, as you go (it prints PASS/FAIL per check), and run them
> through it: the run you report is a `recheck.sh` run. Run anything longer than a few minutes in the
> background. Do not push, merge, comment on tickets or write to shared data outside the test fixtures.

Never give it your diagnosis, your summary of the fix, your risk list or what you already ran. An inherited
conclusion is how a wrong premise passes review.

**A batch** (several tickets in one build or OTA, wreck-it Batch lane): one verifier contract for the batch
head, with every ticket's id, its QA test cases and its PR's claimed fixes, plus the output of
`wreck-it/scripts/scenarios.py pick <base> <head> [--variant V] --tickets <ids>`. Add to the contract:

> This is a batch: <ids>. Your `tc.md` has a `Ticket` column (`*` = shared). Run the picked scenarios once on
> the head build: they are the User journeys and the smoke, and each checkpoint ticks the tickets it cites.
> Keep two devices per platform up for the whole run: head, and base (base build, updates blocked). Run each
> Repro on base right after its row on head, and never reinstall a build per ticket. Record the Build row, the
> watchers and the smoke once for the whole batch. Before each emulator or build, run
> `device-slot wait android|ios|build`. Hand each ticket over as soon as its own rows and the shared rows pass.
> A ticket that fails is reported per ticket; the others are still judged.

**Lint the table before device time, and again before handing back.** The verifier writes `tc.md` first
(every row, results empty) and runs `verdict.py lint <sha> --tc tc.md [--kind] [--tickets] [--scenarios]` from
the repo. It fails on a missing row type, a missing Ticket column, or a result like "carried" or "same". After
the run, `lint <sha> --tc tc.md --final` runs the same TC checks `write PASS` does (results, evidence files next
to `tc.md`, freshness). A verifier never reports a PASS that `--final` rejects; a format reject costs a rerun.

Use several verifiers only when a batch needs more than about 2 hours of device time. Split them by scenario
and platform, never by ticket. One of them owns Build, the watchers, the smoke and the base devices.

## 4. Record the verdict

Check that the verifier's evidence paths exist, and open the wire log or a video. Read its `tc.md`. If a QA
test case from the ticket is missing, or every row is a happy case, the verdict is `ISSUES`.

```
python3 ~/.claude/skills/verify-gate/scripts/verdict.py write <sha> PASS|ISSUES|BLOCKED \
  --verifier "<agent id>" --evidence <path> [--evidence <path> ...] --note "<one line>" \
  --code-review <test-session dir>/review-<head12>.json [--dismiss "<path>:<line> <why>" ...] \
  --tc <evidence dir>/tc.md [--kind bug|task|port] --risk <evidence dir>/risk.md \
  --spot "<ID> ok|mismatch <what the frames show>" --spot "<ID> ..." \
  [--carries <prior sha>]                                          # delta re-verify, step 5
  [--tickets ABC-12:bug,ABC-13:bug,ABC-20:task --scenarios S1,S2]  # a batch
```

`--verifier` is the subagent's agent id, a Codex session id, or the path to the verifier's transcript. A PASS
is refused when:

- that transcript does not exist or never mentions the SHA;
- the code review is for another commit, missed a changed file, no longer matches its transcript, came from
  the verifier itself, or has an open critical/high finding;
- the note names a gap or a defect ("not exercised", "untested", "design limit", "still crashes", "mocked").
  That is ISSUES or BLOCKED. When the phrase describes something else (a part outside the change), pass
  `--gap-ok "<why no user hits it>"`; it is recorded;
- `tc.md` has a result cell that is not `Pass` or `N/A <reason>`, a Pass without evidence, a missing row type
  (Impact, Crash, Perf, Security, Regression, Build and User always; Repro for `--kind bug`, the default; Port
  for `--kind port`), an evidence file that doesn't exist or is older than the commit, or a launch, splash,
  transition, animation or flash row whose evidence has no video;
- `risk.md` misses an R5 label or leaves one empty, or says "Retest by QA: none" while rows are N/A;
- the spot check is missing or found a mismatch.

A batch verdict lists its tickets. Each ticket needs its own Repro (bug) or Port (port) row naming it; the
shared rows count for all. Every `--scenarios` id needs a row. `check <sha> --for resolve --ticket <id>`
refuses a ticket the batch verdict does not list. Leave a failed ticket out of `--tickets` and gate it later on
its own fix. Tickets can be written one at a time at the same head: each `write` lists the tickets that became
ready, so the first ticket reaches QA without waiting for the slowest.

**Base defects inside the ticket's rule are Fails.** `verdict.py` lists every `tc.md` row whose result parks a
defect on the base ("pre-existing", "on base", "base same", "not caused by this"; override the pattern with
`WRECKIT_BASE_PHRASES` or `base_phrases` in the labels file for another language). Tables and `risk.md` in
another language work through `~/.config/wreck-it/labels.json` (`labels.example.json`). `lint` prints them. A PASS needs
`--base-ok "<row ID>: <why it is outside every ticket's expected rule>"` for each, and `risk.md` "Retest by QA"
may not say "none" while any exist. Before passing one, read the ticket's Expected again. A ticket whose
Expected said "close the popup, show the toast on top" covered the network and 401 errors a verifier had
parked on base, and QA reopened it.

**Spot check, as a user.** `verdict.py spot <sha> --tc <tc.md>` picks 2 Pass rows, seeded by the SHA so nobody
picks the easy ones. Give one fresh subagent, neither you nor the verifier, each row's Test case and Expected
plus frames from its video. Ask two things: do the frames show this row's Expected, and would a user get
stuck, confused or misled here? Record each answer with `--spot`. A `mismatch` on either is `ISSUES`.

The `tc.md` with its evidence is the ticket's test table, so nobody writes it twice. Add a row to the run's
decision log (`decision-log` skill) with the verdict, the SHA and the evidence path.

A verdict without a live run (only unit tests, typecheck, reading code) is not PASS: record `BLOCKED` with
what was missing.

## 5. Act on it

- `PASS`: merge pinned to that commit (`gh pr merge <n> --match-head-commit <sha>`,
  `glab mr merge <n> --sha <sha>`, or the API's `sha=<sha>`).
- `ISSUES`: fix, push, have a fresh reviewer review the fix (`code_review.py brief <repo> <prior sha> <new sha>`,
  then `record` with the same range), and verify again at the new SHA with the smallest tier that covers it:

  | The change since the last live verdict | Re-verify |
  |---|---|
  | the shipped artifact is byte-identical (test or tooling only) | delta verifier: hash check, the issue's repro, `recheck.sh` |
  | small fix (≤300 changed lines), same behaviour | delta verifier: the issue's repro, `recheck.sh`, live checks of what the changed files touch |
  | new behaviour, a large diff, a rebase onto new base commits, or no `recheck.sh` | full brief, new verifier |

  A delta verifier is still fresh (never saw the fix). It gets the full brief plus the prior verdict's
  evidence paths, its `recheck.sh`, its issue list and `git diff <prior>..<new>`. It reruns the prior checks,
  proves each issue fixed (red at the prior SHA, green at the new one), and checks what the diff touches.
  Record it with `--carries <prior sha>`. `verdict.py` refuses unless the prior verdict was PASS or ISSUES with
  evidence, the prior is an ancestor, and the delta is ≤300 lines.
- A commit already merged and built keeps its hash. A reopened ticket, or one in test that misses cases, gets only
  the missing rows run on that build (wreck-it R4b), recorded with `write <sha> PASS --supplement --tc <new rows>`.
  It needs a PASS at that commit that lists the ticket; it skips the required row types and the code review (the
  code didn't change) but still checks the verifier, evidence, base parking and the spot check.
- `BLOCKED`: unblock the verifier (device, account, data) or tell the user plainly that the change is not
  verified and why. Never merge on "typecheck passed".
- The user may waive the gate for a SHA, only in so many words. Record it with
  `verdict.py waive <sha> --quote "<their exact words>"`; the script finds the quote in a message the user typed
  in the last 48 hours. Say in the reply that it shipped unverified.

## 6. Release run (R3b): what QA gets

The local PASS allows a merge and a publish only. Resolving the ticket, handing it to QA and the ticket comment
wait for a release PASS: testing on what QA gets is the bar.

1. `verdict.py channel <base> <sha>` suggests the channel from the diff: `ota` (JS and assets only, the app has
   an OTA library, runtime unchanged), `binary` (native change, runtime bump, no OTA), `web`, `service`, `none`.
   Read the reasons it prints. A dependency change needs the native fingerprint compared before you trust `ota`.
2. Ask the user before publishing (it is outward-facing), then ship through the project's own pipeline. Never
   publish from a laptop when CI does it.
3. The same verifier, or a fresh one with the same brief, writes `release.md` from a run on the shipped thing:
   Build (version screen with build number and update group or deploy id), Repro, User, Smoke and Crash. The
   local rows don't repeat. It updates `risk.md` (Release, Retest by QA).
4. Record it:

```
python3 ~/.claude/skills/verify-gate/scripts/verdict.py release <sha> PASS|ISSUES|BLOCKED \
  --verifier "<agent id>" --release <evidence dir>/release.md --risk <evidence dir>/risk.md \
  [--kind ...] [--tickets <same batch>]
```

It refuses without a local PASS for the SHA, without `Channel:` and `Published:` lines, without the five rows,
when the Build row doesn't name what shipped, when evidence is older than `Published`, and "Retest by QA: none"
while a row is N/A. `Channel: none <why>` is allowed for changes that ship nothing. A Fail here is ISSUES: fix,
then rerun the touched rows.

`verdict.py check <sha>` says whether a SHA may merge or publish; `check <sha> --for resolve` whether its ticket
may be resolved or handed to QA. Wire both into a pre-merge hook or CI job if you want the gate enforced.

## Reply

The verdict, the SHA, the evidence paths, and for ISSUES each finding in one line. If the verifier found
something outside the ticket, list it; don't silently fix it in the same change.
