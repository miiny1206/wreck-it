---
name: wreck-it
description: "Test or verify a fix, ticket, diff, branch, release, app or service on the real system, and hand QA something they can act on without asking back. Use for \"test this properly\", \"verify the fix\", \"test before QA\", \"ready for test\", \"before release\", flaky tests. Performance and security testing only when the user asks for it. Every ticket ends with three things: machine proof (repro red on base, then the technique that fits the bug: property, model, fuzz, metamorphic, golden, contract, mutation), evidence on the build QA gets (a screenshot grid of screens x devices, or a short video when the bug is in an interaction), and a handoff that answers what QA would ask. Whole app or release: hunt mode."
---

# wreck-it

*We break it on purpose, so users don't.*

A ticket is done when three things exist, all in one file, `qa.json`:

1. **Proof.** Machine tests that would fail without the change, run by a fresh verifier at the commit.
2. **Evidence.** At most 10 cases per platform, shown on the build QA gets. Each case is a screenshot grid
   (`grid.py`: one table, a column per state, a row per device) or a clip (`film.py`). With `"evidence": "grid"` in
   the team config, the grid is the default and a clip needs `video_reason`: the bug lives in an interaction
   (scroll, swipe, animation, keyboard, a multi-step flow).
3. **Handoff.** Everything QA would otherwise ask: scope, build, platforms, side defects, open
   questions with an owner, setup, dependencies.

A script checks all three (`verdict.py`, verify-gate). Nothing here asks an agent to judge
another agent's prose. When QA asks back or reopens, a new check is added to the script or a new
test to the repo, never a new paragraph here.

Paths: `S=~/.claude/skills/wreck-it/scripts`, `V=~/.claude/skills/verify-gate/scripts/verdict.py`.
Session dir: `~/.claude/test-sessions/<repo>/<TICKET or batch name>/`, holding `qa.json`, `proof.log`,
`grids/` and `clips/`. Team details (language, smoke list, hosts to stub, publisher, check levels, limits)
live in `~/.config/wreck-it/`, never in this skill.

## Team rules (`~/.config/wreck-it/config.json`)

All optional; without them the skill works as described below with clips only. The gate reads them.

| Key | What it does |
|---|---|
| `evidence: "grid"` | A screenshot grid is the default evidence; a clip needs `video_reason` |
| `video_max_seconds` | The longest recording a clip may hold; `film.py compose` refuses a longer one |
| `levels` | File (or object) of check levels: `levels.<name>` with `rank`, `label`, `platforms` (`all` or a number), `video` (false: none), `figma` (compare with the design), `checklist` (item keys or `all`); `items` (key: label QA reads); `diff_needs` (the level a native, dependency or `large_paths` diff needs); `by_hand` (items a person checks, e.g. a real phone: `pass:` names a `qa.hand_tests` id) |
| `ready_limit: {max, cmd}` | At most `max` tickets per project waiting for QA (the project is the id's key prefix, MD-12 -> MD); `cmd <ticket ids>` prints the ids already in Ready for Test and fails on an id it can not place |
| `ota_first: true` | A fix that ships as an OTA is published first and the evidence is shot on it; `shipped` comes before the ready record |
| `ota_publish: "auto"` | The agent publishes the OTA without asking (default: ask the user) |
| `fingerprint: {cmd, cwd, json_path, platforms, install}` | `verdict.py ships --write` runs `cmd` (with `{platform}`) in worktrees of base and head; a changed hash means a binary. The worktrees get the current checkout's deps, so a dependency change is seen only when `install` (e.g. `bun install --frozen-lockfile`) runs in each first. An unchanged hash clears a dependency-only diff for an OTA (with `install`), never a diff with native, plugin or patch files: the fingerprint does not hash every plugin's code (db2d1ce1 patched a pod through a plugin and kept its fingerprint). The result is stored with the commits it was taken on; another base or commit means run it again |

## Roles

- **Writer** (wrote the change): writes the proof tests, drafts `qa.json`: tickets, scope, cases
  with Expected, questions. It never films its own fix and never records the verdict.
- **Verifier** (fresh, never saw the implementation; give it the ticket, `qa.json` and the build,
  not the writer's summary): runs the proof, films, fills results, runs `verdict.py record`.
- Nobody else. Agent reviewers are opt-in: a code review for native, payment, auth or data-loss
  changes (verify-gate). No viewpoint reviewers.

## Step 0: the oracle, before anything runs (15 minutes)

1. Read the ticket, every comment and attachment. Split it into the items it asks for. For each:
   fixed here, or not fixed and where it goes (a ticket id, or why). A ticket that bundles 4 bugs
   with 1 fixed says so in `fixed` / `not_fixed`.
2. When the ticket names a few examples (3 error messages, 2 screens), write the rule behind them as
   one sentence ("every error raised while the cart sheet is open closes it, then toasts") and
   `rg -uu` every place that produces it. Each producer is an input to the Step 1 test or a case;
   a fix that covers only the listed examples is how QA reopened a ticket before.
3. Write each case's **Expected** before running it, from the ticket, the design, the web store
   or a named decision-maker. An Expected written after watching the app is not an oracle.
4. Anything only a person can decide goes in `questions` with that person's name and an `audience`
   (`qa`, `product`, `dev`, `customer`), and is sent to them now, not at handoff: a QA question on the
   ticket, a product or customer question to its owner where they work (their channel, the PM). Only
   `qa` questions go in the QA comment; the rest are on the report page. Something the machine or a
   clip showed misbehaving (an SDK sending at the wrong time, a status set before the user answered) is
   not a question: confirm it on the real system, then file it as a bug ticket in `side_defects`.
5. With `levels` in the team config: pick the ticket's **level** from the code the change touches, not the
   ticket's size, and when unsure take the higher one (`tickets[].level`). The gate refuses a level below
   what the diff needs (native code, a dependency, `large_paths`) unless `level_reason` says why. The level
   says which checklist items to answer (`tickets[].checklist`: `"pass: <case id>"` or `"n/a: <why>"`), on how
   many platforms, whether a video is allowed and whether the screens are compared with the design
   (`tickets[].figma`: the node link, or `"none: <why>"`).
6. Pick the cases. Budget: 10 per platform per ticket, usually fewer.

| Kind | When | How many |
|---|---|---|
| Repro | every bug: the reported steps on the fixed build | 1–2 |
| QA | each test case QA wrote on the ticket | as written |
| Edge | only the edges the proof step showed are risky (a shrunk counterexample, a boundary) | 0–3 |
| Smoke | the app's main journey on this build, list in `~/.config/wreck-it/smoke-<app>.md` | 1 |
| Regression | shared code the diff touches: one case per other caller that a user would notice | 0–2 |

Anything a machine can check better than a camera (counts, every input, every order) goes to Step 1,
not to a clip.

## Step 1: proof (machine, no device)

Pick by the shape of the change. One row is usually enough; the point is that a machine picks
the inputs or tests the tests, not that every row is used.

| The change is about | Technique | The oracle | Tools |
|---|---|---|---|
| State over a sequence: cart, auth, session, consent, queue, retries | **model** / **simulation**: random action sequences against a small model, with faults (storage, network, kill) | invariants after every step ("cart belongs to the signed-in user") | fast-check `fc.commands`, Hypothesis stateful, fake timers |
| A rule over a value: price, size, format, parse, sort | **property** | the rule, never the code's own formula | fast-check, Hypothesis |
| Input from outside: URL, deep link, HTML, payload, file | **fuzz** | no crash, no unhandled throw, a defined fallback | fast-check strings, Jazzer, atheris |
| The same answer under a change: language, currency, platform, order | **metamorphic**: run twice, compare | relation between the two runs | any test runner |
| Large output: rendered HTML, payload, layout | **golden**, approved against an independent source; shoot base too | the approved baseline | snapshots, image diff |
| Someone else's API | **contract**: record the real response once, test against the recording | the recorded contract | fixtures, Pact if both sides are ours |
| The tests themselves (any logic change) | **mutation** on the changed files only | a mutant must make a test fail | Stryker `--mutate <files>`, mutmut, PIT |
| Copy or layout only | none; say so in `techniques_none` and film it | | |

Rules:

- A bug gets a **repro test**: it fails on the base commit and passes on the fix. This is mutation
  testing for free: it proves the test can see the bug. In `proof.repro`, give the `command` that runs
  only that test, its test `files`, and `expect`, a regex the base failure must print (the assertion
  message), so a base run that crashes for another reason does not count; without `expect`, a base run
  that dies loading the test (missing module, syntax error, no tests found) is `error`, not `fail`. List
  the test's helpers in `files` too. `prove` runs it on head, then with every file the branch changed
  except those test files put back to `build.base` (in a batch, `fix_files` limits that to this ticket's
  fix), and writes both results to `proof.log`. Nobody types `base: fail`; the gate reads the log.
- A property or model test records its run count and seed. A failure keeps its shrunk
  counterexample; that case becomes an Edge clip and a fixed example test.
- Mutation: every survivor is killed by a new test or explained (equivalent, logging only).
- Every bug found on the way (by tests or while filming) gets a test that fails without its fix
  and a line in `bugs_found`.
- All of it runs from one command, `proof.command`. The verifier runs `python3 $V prove qa.json`,
  which writes `proof.log` with the commit and exit code. The writer's own test runs do not count.
  `prove` never runs in your tree: it checks `build.commit` out into a throwaway git worktree,
  clones the ignored deps it needs copy-on-write (`node_modules` dirs, `.env*`, plus `proof.clone`),
  runs `proof.setup` if given (codegen, building workspace packages), then the command and each repro,
  and deletes the worktree. Only what is committed is proven; your open files are never touched.
  Commands are relative to `proof.cwd`; one that names a path inside your tree is refused.

## Step 2: evidence

**OTA first** (`ota_first` in the team config). Run `verdict.py ships qa.json --write` first: with a
`fingerprint` command it compares the runtime fingerprint of base and head. When it says `ota`, publish the
OTA to QA's channel (ask the user unless `ota_publish` is `auto`), then
`verdict.py shipped qa.json -- ota --url <manifest> --runtime <rt> --platform <p> --channel <ch>`; set
`build.channel` to `ota` and `build.ref` to the update id (an object `{"ios": "<id>", "android": "<id>"}` when the publish made one update per platform). Install it on the build QA has and shoot the
evidence there; every grid and clip `--build` names the commit and the update id, and `shipped` refuses
when the update on the channel is not `build.ref`. The ticket moves as soon as the ready PASS is recorded.
When it says `binary`, go on as below.

The build otherwise: a local release build of the exact commit, made the way the QA build is made (the CI env
source, release config, the runtime QA's binary has). It counts for merge **and** for Ready for Test:
the run never waits for an upload, so it does not stall overnight. Record it in `build.same_as` (`env`,
`runtime`, `config`). Build with the same env source as CI (its env vault, not only the checked-in env
files), and prove it before the first clip: `$S/env_compare.py <env the local build used> cmd:<CI's env
pull>` must print SAME; put that line in `same_as.env_compare` (the gate requires it). A feature flag the
bundler compiles into the JS leaves no trace build_compare can read; one such flag once cost two rounds
of clips. Its version screen is the first thing in the first clip. If the local build has OTA on, its
version screen must show the embedded bundle, not a downloaded update. When QA's artifact is already at
hand, `$S/build_compare.py <QA's artifact> <local artifact>` is a cheap extra check; record its verdict in
`same_as.compare` (anything but SAME fails the gate).

What QA gets goes in `build.ships`: `ota`, `binary`, `deploy` or `none`. `verdict.py ships qa.json` reads
the diff (native files, dependencies, an OTA library) and says which; the gate rejects `ota` when the diff
needs a binary, unless `build.ships_reason` says why (an unchanged runtime fingerprint). Film once. After
the ready PASS, publishing is a separate, scripted step, never a refilm:

- `ota`: publish only if the user said so for this run, else ask. Then
  `verdict.py shipped qa.json -- ota --url <manifest> --runtime <rt> --platform <p> --channel <ch>`
  (artifact_check: runtime matches, `extra` not empty).
- `binary`: before telling the user, run the store-signing preflight: every signed target in the diff (a
  new app extension, a new bundle id, new entitlements) has its credentials bound in the build service
  for the store distribution, checked the way CI checks them (frozen credentials, no prompt). A local
  release build or a simulator never signs for the store, so it cannot catch this; a missing binding
  once failed the CI store build after the ready PASS. The commands for this team's build service are
  in `~/.config/wreck-it/`. Then tell the user a new binary is needed (version, build number, brands) and stop there. When
  they upload it: `verdict.py shipped qa.json -- binary <ipa|apk>`, or, with no file at hand,
  `--ref "TestFlight 6.2.8 (27)" --quote "<their words saying it is up>"`.
- `deploy`: the same with the deploy id; `none`: `verdict.py shipped qa.json --ref none`.

Moving the ticket (`check --for resolve`, the ticket hook) needs the ready PASS plus `shipped`.

Platform-specific code (native, a platform branch)
is shown on every platform; shared logic is shown once, and the other cell says
`not filmed: shared JS, same code path`. A level with `platforms: 1` needs one platform; a small change
that touches a modal, the bottom of the screen or the safe area is still shot on both. A clip on a simulator or emulator is fine when the
behaviour doesn't depend on hardware; push delivery, camera, biometrics, low RAM and real store
billing go to a QA hand test on a real phone (`qa.hand_tests`, each with why).

Requests: run the proxy with the wire logger so every clip shows the traffic. Third-party hosts
that would write into a real project are answered locally (`wire_stub`), unless the case needs real
delivery.

```bash
mitmdump -p 8080 -s $S/wire_log.py --set wire_out=$DIR/wire.jsonl --set wire_stub="$(cat ~/.config/wreck-it/stub-hosts)"
```

**Grid** (the default with `evidence: grid`). One table: a column per state the ticket names (market, language, guest or
signed in), a row per device of the team's fixed set; a design row (`--platform design`) puts the
Figma node above the screens. The page holds the screenshots, so it uploads as one file.

```bash
python3 $S/grid.py add $DIR/grids REPRO-01 --row "NL, guest" --device "Pixel 360dp" --platform android --shot s1.png
python3 $S/grid.py add $DIR/grids REPRO-01 --row "NL, guest" --device "Figma" --platform design --shot node.png
python3 $S/grid.py add $DIR/grids REPRO-01 --row "BE, signed in" --device "iPhone SE" --platform ios --shot s2.png \
  --fail --note "total wraps under the button"      # a screen that misses Expected
python3 $S/grid.py compose $DIR/grids REPRO-01 --shows "..." --expected "..." --result Pass \
  --build "6.2.8-30 OTA 1a2b3c, commit abc1234" --row-result "NL, guest=Pass"
```

The case's `grid` is `grids/REPRO-01.json`. The gate checks the page is unchanged since compose, its record
matches the copy inside the page, no screenshot is older than the commit, the build names the commit (and,
with `ota_first`, the OTA), the result agrees with the case and the platforms are covered. A shot added with
`--fail` stops a compose that says Pass. A new build starts over: `grid.py reset $DIR/grids REPRO-01`, then
shoot again; shots never pile onto the ones from the old build.

**Clip** (an interaction, at most `video_max_seconds`, one point per clip). Per case:

```bash
<device> record start                      # agent-device / Playwright video / screen capture
python3 $S/film.py start $DIR/clips REPRO-01 ios
python3 $S/film.py step  $DIR/clips "Sign in as account A, add 2 items"
python3 $S/film.py check $DIR/clips "Cart badge shows 2"          # --fail when it doesn't
python3 $S/film.py step  $DIR/clips "Sign out"
python3 $S/film.py check $DIR/clips "Cart is empty, badge 0"
<device> record stop -> raw.mp4
$S/film.py compose $DIR/clips --video raw.mp4 --wire $DIR/wire.jsonl --hosts 'myshopify|exponea' \
  --fields operationName,type --counter shopify=myshopify --counter bloomreach=exponea \
  --shows "..." --expected "..." --result Pass --build "6.2.8 (24) OTA 1a2b, commit abc1234"
```

GETs of images, fonts, styles and media, and of file-only CDN hosts, are hidden by default (not with
`--hosts`; `--exclude ''` shows them): they bury the requests that prove the fix. `--offset S` is how many seconds the recording started
before `film.py start`. Small evidence (a notification icon, a badge count, a price) is unreadable at
clip size: `--zoom x,y,w,h@t1-t2` (fractions of the recording, seconds of the clip) boxes it on the app
and shows it enlarged in the lower half of the panel.

Checks the script adds by itself, so nobody has to remember them: `--expect-count label==N` (or
`<=N`) over a `--counter` fails the clip on a duplicate or missing request; every clip with `--wire`
is scanned for plain http and secrets in URLs; `--flash` runs `visual_watch.py` and is required on
the Smoke clip and every clip that starts with a cold start. A flash is a short (≤0.6 s) plain white or
black run between frames with content; a screen that stays plain is printed as HOLD and does not fail. A failed auto check with `--result
Pass` stops the compose.

The gate reads the record `film.py compose` writes next to each clip (`clips/<case>-<platform>.json`):
the clip must be non-empty, unchanged since compose (sha256), its `--build` must name `build.commit`
(7+ hex chars), and its result must agree with the case. A clip not made by `film.py` does not count.

The clip shows the app on the left; Expected, checks and requests on the right; the step and
counters at the bottom; a result card at the end. The case id and platform name the file:
`clips/REPRO-01-ios.mp4`. Web and API runs film the browser or a terminal the same way.

While filming, keep a crash watcher on (Android `adb logcat -b crash`, iOS `.ips` newer than the
start, browser `pageerror`, service 5xx). A crash is a case result of Fail, whatever the case was.

A case that fails: log it in `bugs_found`, fix it (the writer), add its test, rebuild, shoot it again. The
result becomes `Pass after a fix` and the note says which build had the bug.

## Step 3: handoff

Fill the rest of `qa.json` (schema below), then:

```bash
python3 $V status qa.json --stage ready      # what is missing; the resume point
python3 $V record qa.json --stage ready --verifier <verifier agent id>
python3 $S/report.py publish qa.json --slug app-153 --attach APP-153 --mention "<QA user id>:<QA name>"
```

**Small or large.** `--report auto` (the default) decides:

Grid pages always go to the publisher (a tracker downloads an attached .html instead of showing it); the
case row links them, opened in a new tab.

- **Small** (at most 5 cases, at most 1 hand test, one ticket, no reviews or release blockers): no page.
  The clips and stills are attached to the ticket (`--attach`), and each one is alone in its table cell, so it
  plays inline in the comment; with `"comment_clips": "link"` in `config.json` each clip is instead a link that
  opens the video in a new tab. The comment is the whole handoff.
- **Large**: a report page (`report.html`, summary and
  figures, scope, cases with a video per platform, hand tests, regression, before release, risks,
  machine tests with bugs found, reviews, open questions), uploaded through the publisher, plus a
  short comment that links it. Without `--attach`, clips and stills go to the publisher as well. A rerun uploads only files that changed.

Mention the person who has to act: the QA who reported the ticket (its author, or the Reporter
field), and the owner of each open question. `--mention <user id>:<Name>` puts them at the top.

The comment also carries the ticket's check level, its checklist answers (`Keyboard: ✅ (C2)`, `Push: N/A
(why)`), the design link and side defects marked `pre_existing` (seen during testing, there before this
change, filed as their own ticket).

Post `comment.md` on the ticket and move the status. The comment and the report are in the
language set in `~/.config/wreck-it/config.json` (default English; the gate rejects other text when
`language` is `en`). The reader is a QA who does not read code: no tool, protocol, event or commit names
in what they read, and no machine-proof numbers. Write `tickets[].summary`, `cases[].qa_text` (falls back
to `shows`), setup, hand-test steps and side-defect `what` in the words the app shows on screen. The
comment, in this order: mentions, status and what changed for the user; **Build to test** (the build
number QA installs, nothing else); **What QA does** (watch the videos, or which hand tests); **Before you
start** (setup); defects filed during testing; one table of the filmed cases, where watch notes sit in the
case's row and each still is a row of its own (never a loose image); one line counting the cases only a
machine checks; hand tests; questions for QA; one italic footer for developers (report link, machine
proof). Review findings, dependencies, signing, risks, release blockers, not-fixed items and questions for
anyone else are on the report page, never in the comment. In a batch, each ticket's comment holds only
its items (tag questions, risks and hand tests with `ticket`, dependencies and side defects with `for`).

## qa.json

```json
{
 "tickets": [{"id": "APP-153", "kind": "bug", "title": "...", "summary": "one or two sentences QA reads first",
              "fixed": ["..."],
              "not_fixed": [{"item": "...", "ticket": "APP-170"}], "platform_note": "",
              "film_reason": "only when more than 3 cases are filmed: why a machine cannot check them",
              "level": "with levels: small|medium|large|reopen (the team's names)", "level_reason": "",
              "checklist": {"keyboard": "pass: QA-02", "push": "n/a: no push on this screen"},
              "figma": "https://figma.com/...node-id=... or none: <why>"}],
 "headline": "One or two sentences on what is true now.",
 "platforms": ["ios", "android"],
 "build": {"version": "6.2.8 (24)", "channel": "local|ota|binary|deploy", "ref": "filled by shipped, or the QA build id",
           "ships": "ota|binary|deploy|none", "ships_reason": "only when overriding `verdict.py ships`",
           "fingerprint": {"ios": {"base": "<hash>", "head": "<hash>"}, "commits": "<base>..<head>", "deps_installed": true},
           "same_as": {"env": "CI env vault, staging", "runtime": "6.2.8", "config": "release", "compare": "optional: SAME"},
           "bundle": "bundle id and which store/staging", "commit": "<sha>", "base": "<base sha>",
           "qa_build": "the build QA installs, filled when it is out: staging 6.2.8 (27), iOS and Android",
           "contains": ["APP-153"], "missing": ["what QA might expect that is not in it"]},
 "proof": {"command": "bun run --filter app test -- cart", "cwd": "/path/to/repo/subdir (mapped into the worktree)",
           "setup": "optional: runs once in the worktree before the tests", "clone": ["optional ignored paths to clone"],
           "repro": [{"ticket": "APP-153", "test": "file::name", "command": "bun run jest cart.test.ts -t 'keeps owner'",
                      "files": ["src/cart/cart.test.ts"], "expect": "Expected.*owner",
                      "fix_files": ["src/cart/useCart.ts"]}],
           "techniques": [{"name": "model", "target": "...", "runs": 1000, "seed": 42, "result": "pass", "found": ""}],
           "mutation": {"tool": "stryker", "files": ["..."], "killed": 40, "total": 44, "score": 91,
                        "survivors_note": "4 equivalent", "survivors_unexplained": 0},
           "suites": "app 412/412"},
 "cases": [{"id": "REPRO-01", "ticket": "APP-153", "kind": "Repro", "shows": "...", "qa_text": "the same in screen words, for QA", "expected": "...",
            "result": "Pass", "grid": "grids/REPRO-01.json",
            "ios": "clips/REPRO-01-ios.mp4 (a clip, only with video_reason)", "android": "not filmed: shared JS, same code path",
            "video_reason": "the bug is in the swipe",
            "note": "", "watch_note": "only what QA must know to read this video right (a relaunch by the driver)",
            "stills": [{"src": "zoomed frame of evidence too small in the video", "caption": "status bar icon"}],
            "from_proof": "Edge only: the counterexample that showed the risk",
            "caller": "Regression only: the other caller of the shared code"},
           {"id": "M-01", "ticket": "APP-153", "kind": "Machine", "shows": "...", "expected": "...",
            "covered_by": "the test in proof.command that checks it", "result": "Pass"}],
 "qa": {"setup": ["Switch the phone to Dutch", {"text": "Open the app once before the push", "ticket": "APP-153"}],
        "hand_tests": [{"id": "RD-1", "device": "iPhone", "ticket": "APP-153",
        "steps": "...", "expected": "...", "why": "push delivery needs a real phone"}]},
 "questions": [{"q": "...", "owner": "a person's name", "audience": "qa|product|dev|customer",
                "ticket": "APP-153", "answer": ""}],
 "side_defects": [{"what": "...", "ticket": "APP-171", "for": "APP-153", "pre_existing": false}],
 "dependencies": [{"ticket": "APP-52", "status": "Need Info", "note": "..."}],
 "risks": [{"risk": "...", "what": "..."}],
 "release_blockers": [{"item": "publish package x", "why": "CI of every brand fails without it"}],
 "regression_summary": "No regression found. ...",
 "regression": [{"code": "shared code changed", "effect": "effect on other callers or brands"}],
 "reviews": [{"reviewer": "QA lead", "verdict": "Pass with conditions", "points": "where each point stands now"}],
 "bugs_found": [{"id": "B1", "bug": "...", "severity": "High", "status": "Fixed"}],
 "writer": "<writer session or agent id>"
}
```

Empty lists are fine and say "I looked". Missing keys fail the gate. `verdict.py status` prints the
next steps in this order before what is missing; after a context compaction, follow that list.

## Batch: several tickets in one build

With `ota_first`, a batch is one OTA: a few tickets, moved to Ready for Test as soon as it is out. Do not
hold finished tickets back to hand them over together. `ready_limit` caps how many wait for QA; past it,
cross-check another developer's ticket before handing over more.

Batch only tickets that ship the same way. A native change in one ticket (a plugin, an extension,
signing) rebuilds the build and refilms every ticket in it; JS-only tickets go in their own batch and
reach Ready while the native one is still building. `verdict.py status` says so when a batch's
`fix_files` mix the two. Keep native setup outside the run (Apple IDs, profiles, store config): do it
before the build, not between clips.

One `qa.json` with every ticket in `tickets` and `ticket` on each case. Build, smoke and the crash
watcher run once. Keep one device per platform up for the whole batch. Split verifiers by area
(cart, account, push), never one per ticket. `report.py html --ticket APP-153` and
`report.py comment --ticket APP-153` give each ticket its own page and comment;
`verdict.py check <sha> --for resolve --ticket APP-153` gates each one; several sessions on one
commit each keep their own verdict, and `check` without `--ticket` needs every ticket on it to pass.

## Unattended runs

A run that reaches the ready PASS is done for the night even when the build is not out yet: the comment
and report are drafted, and the last message names the one thing the user does (publish the OTA, or build
and upload binary X), then the `shipped` command that finishes it. Keep a `decision-log`. Decide cheap things yourself and log them. A question only a person can
answer goes in `questions` and the run continues with the rest. A step stuck for 30 minutes is
logged and skipped, not retried all night. Devices: ask `device-slot` before booting or building.

## One skill version per run

A run finishes on the wreck-it version it started with; `proof.log` records it (`wreckit=`). Pull or edit
the skill between runs, not during one: each mid-run change means reworking `qa.json` and proving again.
A hole found mid-run goes into the decision log and is fixed after the run, unless it lets a wrong PASS
through.

## Resuming

`python3 $V status <session>/qa.json` prints what is still missing. That list, not a summary, is
the next step. If HEAD moved since `build.commit`, rerun the proof; clips stay valid when the new
commits don't touch the files of the fix (the gate checks this).

## Hunt mode

A whole app, a release or "find bugs in X": read `references/hunt.md` (charters, signals, stability,
performance). Each bug a hunt finds ends up as a repro test and a clip in a `qa.json`.

## References

- `references/procedures.md`: the nine techniques in depth, with when each one pays off.
- `references/bug-patterns.md`: where bugs cluster, by area.
- `references/mobile.md`, `web.md`, `api-backend.md`: drivers, proxies, crash watchers per platform.
- `references/performance.md`, `security.md`, `attacks.md`: only when the user asks for a performance
  or security test. A ticket never gets perf, security or "what the user sees" rows by default.
- `scripts/visual_watch.py`: flags white or black flashes in a clip (launches, transitions).
