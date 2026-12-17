---
name: wreck-it
description: "Test or verify a fix, ticket, diff, branch, release, app or service on the real system, and hand QA something they can act on without asking back. Use for \"test this properly\", \"verify the fix\", \"test before QA\", \"ready for test\", \"before release\", flaky tests. Performance and security testing only when the user asks for it. Every ticket ends with three things: machine proof (repro red on base, then the technique that fits the bug), evidence on the build QA gets (a screenshot grid, or a short clip when the bug is in an interaction), and a handoff that answers what QA would ask. Whole app or release: hunt mode."
---

# wreck-it

A ticket is done when `qa.json` holds three things and `verdict.py` passes:

1. **Proof.** Machine tests that fail without the change, run by a fresh verifier at the commit.
2. **Evidence.** At most 10 cases per platform on the build QA gets: a screenshot grid (`grid.py`), or a clip
   (`film.py`) when the bug is in an interaction.
3. **Handoff.** What QA would otherwise ask: scope, build, platforms, side defects, questions with an owner,
   setup, dependencies.

Order, so nothing is shot twice:

1. Reproduce on base. For a bug, record the before right then (`case.before`); base does not change, so it
   is never shot again. A task has no before.
2. Fix, with the proof tests and the machine regression (Step 1).
3. Freeze the commit: the verifier runs `verdict.py prove`, then the code review when verify-gate calls for one.
4. Shoot last, once, on the build QA gets: the after of each bug, or for a task its QA and Edge cases,
   plus Smoke and Regression.

The gate rejects an after grid or clip made before the passing `prove`: a fix from the proof or the review
would leave it showing other code.

The scripts enforce the details. `verdict.py status qa.json` prints what is missing, in order; that list is
the next step, also after a context compaction. When QA asks back or reopens, add a check to a script or a
test to the repo, never a paragraph here.

Paths: `S=~/.claude/skills/wreck-it/scripts`, `V=~/.claude/skills/verify-gate/scripts/verdict.py`. Session
dir: `~/.claude/test-sessions/<repo>/<ticket or batch>/`. Team details live in `~/.config/wreck-it/`.

## Roles

- **Writer** wrote the change. It writes the proof tests and drafts `qa.json` (tickets, scope, cases with
  Expected, questions). Before handing over, it runs `/deslop` on its diff. It never films its own fix and
  never records the verdict. A look at the fix on a device while fixing is a preview: no grids, trims or
  captions, never reported as evidence.
- **Verifier** is fresh and never saw the implementation. Give it the ticket, `qa.json` and the build, not the
  writer's summary. It runs the proof, shoots the evidence, fills results and runs `verdict.py record`.
- Nobody else, unless verify-gate asks for a code review (native, payment, auth, data loss).

## Step 0: the oracle, before anything runs

1. Read the ticket with every comment and attachment. Split it into items: fixed here, or not fixed and
   where it goes (`fixed`, `not_fixed`).
2. When the ticket gives examples, write the rule behind them in one sentence and `rg -uu` every place that
   produces it. A fix that covers only the listed examples gets reopened.
3. Write each case's **Expected** before running it, from the ticket, the design, the web store or a named
   person. An Expected written after watching the app is not an oracle.
4. A decision only a person can make goes in `questions` with an owner and an `audience`, and is sent now.
   A misbehaviour the system showed is not a question: confirm it, file it, list it in `side_defects`.
5. With team `levels`: pick the level from the code the change touches; when unsure, take the higher one.
6. Pick the cases, usually fewer than the budget:

| Kind | When | How many |
|---|---|---|
| Repro | every bug: the reported steps on the fixed build | 1-2 |
| QA | each test case QA wrote on the ticket | as written |
| Edge | an edge the proof step showed is risky | 0-3 |
| Smoke | the main journey, from `~/.config/wreck-it/smoke-<app>.md` | 1 |
| Regression | one per other caller of shared code the diff touches | 0-2 |

Anything a machine checks better than a camera (counts, every input, every order) goes to Step 1.

## Step 1: proof

Pick one technique by the shape of the change. A machine picks the inputs or tests the tests.

| The change is about | Technique | Oracle |
|---|---|---|
| State over a sequence (cart, auth, session, queue, retries) | model: random action sequences with faults | invariants after every step |
| Two async things racing (stale response, parallel token refresh, timer during a transition) | simulation: a scheduler and a fake clock pick the order | invariants under every order |
| A rule over a value (price, format, parse, sort) | property | the rule, never the code's own formula |
| Input from outside (URL, deep link, payload, file) | fuzz | no crash, a defined fallback |
| The same answer under a change (language, currency, order) | metamorphic | relation between two runs |
| Large output (HTML, payload, layout) | golden against an independent source | approved baseline |
| Someone else's API | contract on a recorded response | the recording |
| A rewrite, migration, or the same calculation in two places | differential: the same generated inputs through both | the other implementation (`against`) |
| A route, handler or permission check of a multi-user or multi-tenant API | authz: every route from the router × every actor | denied cells get 401/403/404 with no payload |
| Any logic change | mutation on the changed files | a mutant must fail a test |
| Copy or layout only | none, say so in `techniques_none` | |

- A bug gets a **repro test** that fails on base and passes on the fix. Put it in `proof.repro` with
  `command`, `files` and `expect` (a regex the base failure prints). Nobody types the base result: the gate
  reads `proof.log`.
- No fixed waits in proof tests (`sleep`, `waitForTimeout`, a `setTimeout` promise): time goes through a fake
  clock or a scheduler. The gate reads the files named in repro and technique `files` at the commit and
  names the line; keep shared wait helpers out of them too.
- Property and model tests record run count and seed. A shrunk counterexample becomes an Edge case and a
  fixed example test.
- Every mutation survivor is killed by a new test or explained.
- Every bug found on the way gets a failing test and a line in `bugs_found`.
- The verifier runs `python3 $V prove qa.json`. It proves the committed `build.commit` in a throwaway
  worktree; the writer's own runs do not count.

## Step 2: evidence

Shoot only after `prove` passed at the commit and any due code review is settled. Shoot on the build QA gets. `verdict.py ships qa.json --write` says whether that is an OTA or a binary;
`references/shipping.md` has the OTA-first flow, the local release build and its env check, and the
store-signing preflight.

```bash
# grid: a column per state, a row per device
python3 $S/grid.py add $DIR/grids REPRO-01 --row "NL, guest" --device "Pixel 360dp" --platform android --shot s1.png
python3 $S/grid.py compose $DIR/grids REPRO-01 --shows "..." --expected "..." --result Pass --build "<version>, commit <sha>"
# clip: steps and checks over a recording, requests from the wire log
python3 $S/film.py start $DIR/clips REPRO-01 ios
python3 $S/film.py step  $DIR/clips "Sign in, add 2 items"
python3 $S/film.py check $DIR/clips "Cart badge shows 2"
python3 $S/film.py compose $DIR/clips --video raw.mp4 --wire $DIR/wire.jsonl --shows "..." --expected "..." --result Pass --build "..."
```

`references/evidence.md` covers the wire logger, stubbed hosts, zoom, request counters, flash detection and
what the gate checks on each grid and clip.

- Platform-specific code is shown on every platform. Shared logic is shown once; the other cell says
  `not filmed: shared JS, same code path`.
- Push, camera, biometrics, low RAM and store billing go to `qa.hand_tests` on a real phone, with why.
- Keep a crash watcher on while shooting. A crash fails the case.
- A failing case: log it in `bugs_found`, the writer fixes it with a test, rebuild, shoot again. The result is
  `Pass after a fix`.

## Step 3: handoff

Fill the rest of `qa.json` (`references/qa-json.md`). Run unslop (pstack, when installed) on the prose QA reads: `summary`,
`qa_text`, setup, hand-test steps, side-defect `what`. Write it in the words the app shows on screen, with no
tool, event or commit names. Then:

```bash
python3 $V status qa.json --stage ready
python3 $V record qa.json --stage ready --verifier <verifier id>
python3 $S/report.py publish qa.json --slug <slug> --attach <TICKET> --mention "<user id>:<name>"
```

`report.py` picks a ticket comment (small) or a report page plus a short comment (large).
`references/handoff.md` says what goes in each and in what order.

## More, read only when it applies

- `references/config.md`: the team rules in `config.json` (grid evidence, levels, ready limit, OTA first,
  fingerprint).
- `references/batch.md`: several tickets in one build, unattended runs, one skill version per run.
- `references/hunt.md`: a whole app, a release, or "find bugs in X".
- `references/procedures.md`: the techniques in depth. `references/bug-patterns.md`: where bugs cluster.
- `references/mobile.md`, `web.md`, `api-backend.md`: drivers, proxies and crash watchers per platform.
- `references/performance.md`, `security.md`, `attacks.md`: only when the user asks for that test.
