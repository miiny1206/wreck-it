# Hunt mode: whole app, release or service

Loaded only for a hunt (crash hunt, release sweep, "find bugs in X"), not for a ticket. A ticket uses the three outputs in SKILL.md. What a hunt finds still ends as cases in qa.json: each bug gets a repro test and a grid, or a clip when the bug is in an interaction.

### The evidence rule: integration and mutation, every charter

**Only an integration test against the real system counts as verification.** That means the real
build (simulator, device, browser, deployed service) exercising the real dependency end to end
(real backend, real third-party account, real OS services), asserted at the boundary (the request
on the wire) and on the dependency's side (their dashboard, their API, the DB row). Unit tests,
mock tests, jest, tsc and lint are build hygiene: they run first and must pass, but they never
tick a checklist item and never justify "done", a commit or a release. A mock only confirms what
its author believed; the bugs that ship are where that belief was wrong (a missing SDK argument, a
wrong attribute key, a silent 4xx).

Generative procedures (fuzz, property, model-based, simulation, mutation scores) find bugs and
harden suites. They don't tick a charter on their own. The feature is still verified by an
integration run.

**Every charter gets a mutation run and a stability run.** An oracle can fail two ways: blind
(stays green when the code is broken) and noisy (goes red when nothing is broken). The mutation
pass proves it isn't blind: break the thing on purpose, watch it go red, revert, watch it go green
(step 6). The stability pass proves it isn't noisy: the same test on unchanged code, many times,
zero retries, always green (step 6b). A flaky test is as useless as a blind one, and a retry that
turns it green hides both the flake and any real intermittent bug behind it.

- An `[x]` needs an observation from the real run and an evidence path.
- "Tests pass" is never a status on its own. Say what ran for real and what did not.
- No device, account or environment? The item is `[-]` with the reason and the verdict says "not
  verified". Never substitute a mock and call it covered.
- Automated tests only where they pay back: the Repro row (it reruns as a regression) and the app
  smoke where the app already has an e2e suite. Run the mutation against those tests: the test
  itself must go red. Other TC rows are runs with a grid or clip, not tests. Find where tests live before
  writing any: a `playwright.config.*`, a Maestro or Detox folder, an `e2e/` or `tests/` directory,
  or a separate e2e project next to the repo (mobile: `mobile.md`). Follow its conventions; create
  a new project only when none exists, and say so in `plan.md`.
- An app with its own control script (one that starts it signed in against a test environment and
  records the wire) is driven through that script. Save its checks in the test-session dir so they
  rerun like any test. "Needs someone to log in" is not a reason to skip a live check.
- Plan and judge every run here. A test runner's own docs or skill are the tool manual: how to
  install, drive and debug it.
- Mobile TC rows run through a device tool (agent-device, Maestro or similar). Each row gets a grid, or a
  clip for an interaction, per platform at the SHA. The Repro row and the app smoke are also tests in the app's
  e2e suite (`mobile.md`), so Regression can rerun them. Web rows run in the browser with a
  recording, or as Playwright tests when the project has a suite. A shell-script-only check is not
  evidence: nothing can rerun it and nobody can watch it.

### Shared environments

Other people use the test and staging environments too. Before the first write to a shared app,
dump its data and restore it byte for byte when done. Where a write isn't needed, check without
saving. Don't create accounts on shared stores. Write in `plan.md` which fixtures you touched.

If the environment breaks mid-run (someone else's deploy, the identity provider down), note the
time, show that our change doesn't touch the broken part, keep the passes from before that time,
and mark the rest "retest when fixed". It's not a bug in the target.

### 0. Scope

Name the target and its scope in the first line of `plan.md`. The loop is the same; the scope sets
where signals come from and how deep each step goes.

| | Change (ticket, diff, branch) | App or brand (before release, crash hunt) | Service or integration |
|---|---|---|---|
| Question | does it work, what did it break? | where does it crash, hang, stick, feel slow? | does it hold its contract under faults and load? |
| Signals | ticket, diff, blast radius | production crashes, ANRs, hangs, reviews; earlier sessions' open bugs | APM errors, p95, alerts, logs |
| Model centre | what the diff touches and its consumers | every screen the customer passes, lifecycle, every integration, resources | endpoints, data, jobs, consumers (old app versions) |
| Always run | charters from the diff + blast-radius regression | critical path, the platform's default set (step 4), security, network faults, soak + monkey, perf, motion, upgrade | contract, fault matrix, idempotency, authz, load |
| Perf and motion | when a trigger fires (step 7) | always | load and latency |
| Done means | gate (step 8) before commit or Ready for Test | release verdict | gate before deploy |

### 1. Signals and research

What real users hit outranks anything you can imagine, and facts nobody looked up are where the
model goes wrong. Timebox 15–45 min, scaled to risk. Local sources first (code, git log, memory,
`node_modules` sources); for anything off this machine use a research subagent or a web search
with the primary source quoted. Never state a version's behaviour from memory.

- **Ticket and diff** (change scope): read the ticket in full in your issue tracker, with every
  comment and attachment: acceptance criteria and what the reporter implicitly expects. The
  reporter's explanation is a hypothesis to check (step 1a), not a fact. `git diff <base>...HEAD
  --stat`, then the files. List every shared module the diff touches: that is the blast radius,
  and it reaches screens and endpoints the ticket never mentions. Config, flags, brands and
  environments the change behaves differently under.
- **Production** (app and service scope; for a change, the area it touches): your crash and APM
  tools (Crashlytics, Sentry, New Relic, Play Console vitals, Xcode Organizer), last 30 days, this
  app or service only: crashes grouped by signature with count, users, versions, OS, device, the
  breadcrumbs before them; handled exceptions and HTTP errors (what fails quietly). The Xcode
  crashes organizer leaves out watchdog, jetsam and thermal kills, so a clean crash list is not a
  clean app. Store reviews and support tickets mentioning crash, stuck, slow, freezes. Check what
  a signal belongs to: data under a shared entity may come from another app.
- **History**: linked and parent tickets, the source implementation when porting (its commits, QA
  comments, follow-up bugs), earlier tickets and test sessions in the same area.
- **Contracts**: official docs of each external API or SDK for the version in use: required
  fields, identity rules, rate limits, batching, what it silently drops.
- **Changelogs**: release notes, migration guides and open issues for every dependency the diff
  bumps or pins. Signature changes hide here (a new required argument that, missing, yields
  `$undefined` instead of an error).
- **Prior art**: how the same feature behaves elsewhere (the web store, other brands, the reference
  app). Its payloads and its behaviour are the expected values.
- **Platform**: OS, browser and device behaviour that differs, and what only real hardware shows.
- **Performance**: hot paths the target touches, existing baselines and budgets.

Write `## Signals` and `## Research` in `plan.md`: one line per finding with its source and the
variable, invariant or charter it produced. A finding that changes nothing in the model is trivia;
drop it. A production crash you cannot reproduce still gets a charter (the conditions in its
breadcrumbs). Unknowns go to `Open questions`.

### 1a. Premise and fresh eyes (change scope: always, before the plan is shown)

**Gate:** `plan.md` holds `## Premise` and `## Feature map` before you run anything. No unit test,
probe script, e2e or device run comes first. Write them right after reading the ticket and the
diff.

The ticket is a hypothesis, and so is the fix. Tickets get reopened for two reasons: the fix was
tested well against a wrong premise, or it was tested only where the implementer looked.

1. **Claims.** Put the ticket's claims in a table in `plan.md`:
   `claim | who saw it, where (machine, timezone, account, app, build) | source (screenshot, log, customer's words, our inference) | checked against | confirmed / refuted / unverified`.
   A screenshot shows one viewer's screen. It does not show what was stored or what the customer
   saw. Check each claim on the real system with read-only access: production logs, DB rows, the
   API response, the request on the wire, the commit in the build. Code shows what can happen, not
   what did. Read-only checks don't need the go.
2. **Does the diff change the reporter's case?** Walk the fix through the reporter's actual
   environment (their timezone, account, app version, data). If nothing changes there, it cannot
   be the fix. Stop and say so before testing anything else.
3. **Fresh eyes.** A session that wrote, reviewed or discussed the fix carries the fixer's
   conclusions. Spawn a subagent and give it only the raw ticket text as pasted (attachments as
   paths), the repo path and the `base..HEAD` range. Do not give it your diagnosis or your plan.
   Ask for the claims it would check, every entry point of the feature, and its own charters. Each
   item it raises that you didn't becomes a charter, or a `[-]` with the reason. Skip this only
   when the session has seen nothing but the ticket and the diff.
4. **Feature map, not ticket scope.** The ticket names one screen, but users reach the feature from
   several. Grep the changed field, endpoint, component and UI copy across every app and brand in
   the repo. Write `## Feature map` in `plan.md`, one row per place:
   `place (file:line) | app / brand | enters, shows, sends, stores or reads back | charter or [-] why`.
   Add a row for every case the ticket itself lists (a flows table, numbered repro steps, QA's TC
   list in comments or attachments), named as the ticket names it. A row without a charter or a
   reason is a gap in the plan.
5. **Status codes → expected outcome.** For each error path, list the status codes and bodies the
   server actually returns (from the ticket's logs, the HAR, production logs), not the ones you
   expect. "Invalid refresh token" may come back as 400, not 401. Write them as a table:
   `code + body | where seen | expected app behaviour (e.g. sign out / keep session / no retry) | charter`.
6. **Wire oracle per charter.** A unit test of a helper is build hygiene. Each charter names at
   least one oracle at the boundary: the request captured from the running app (proxy, HAR,
   network panel), with the count and payload it must have, or the stored row.
7. **Build line.** The checklist gets
   `- [ ] BUILD the build QA receives contains <sha> (how checked: version/build number → commit)`.
   QA testing a build without the fix makes every result meaningless.

Timebox: 20–40 min. The result goes at the top of the plan as `## Premise`. If a claim that decides
the fix is refuted or unverified, that is the first line you show the user.

### 2. Model

Short, concrete lists in `plan.md`, no generic filler.

- **Variables**: everything that can vary. Obvious ones (inputs, choices) and hidden ones: time,
  order, count, prior state, config, locale, network, identity, version, brand, build type.
- **States and transitions**: the state list and events. For each (state × event) pair in scope
  ask "what happens?". Unasked pairs are where bugs sit. For an app: first launch (every permission
  answer), returning guest, signed in, upgrade over the store build's data, offline, background →
  resume, process death → restore.
- **Entities**: each noun in scope. Create, read, update and delete it in each context, including
  "deleted or changed elsewhere while we hold it".
- **Ecosystem and fault matrix**: every boundary (commerce API, customer accounts, BFF, email and
  CRM, reviews, wishlist, loyalty, push, analytics…) × every fault kind (timeout, 5xx, 429, silent
  reject, malformed body, duplicate, slow, offline → online, disk write fails). Each cell gets an
  expected behaviour and where it is checked, or `[-]` with why it can't happen. Nygard's
  antipatterns name what to look for: integration points, slow responses, unbounded result sets,
  blocked threads, chain reactions, retries without backoff (dogpile, self-denial).
- **Resources** (Gregg's USE: utilisation, saturation, errors): main or JS thread, UI thread,
  memory, network, storage, battery; on a service CPU, connections, pool, queue depth. For each:
  what saturates it here (a long list, an image grid, a big cart, polling, a cache-write loop, a
  retry loop, an unbounded query).
- **Trust boundaries** (`references/security.md`): every role and tenant that can reach the target,
  every place user- or merchant-entered content is rendered back, every token and secret the code
  handles. Each one gets an authz or injection variation.
- **Never / Always**: invariants that must hold under every variation, each with its oracle (where
  you look) and its mutation (the break that must turn the oracle red). Oracles check intent, what
  the user or the other system sees (the request on the wire, the profile on the dashboard, the
  total on screen, the saved row), never internal state such as a reducer flag: an internal oracle
  passes when the code is consistently wrong. Defaults for every target, with the oracle per
  platform:

  | Invariant | Mobile | Web | API / backend |
  |---|---|---|---|
  | Never a crash | crash buffer / `.ips` empty for the session | no `pageerror`, no unhandled rejection, no `console.error` that isn't on an explicit allowlist | no 5xx, no unhandled exception in the service log |
  | Never stuck | every launch reaches an interactive landmark within 10 s | every route reaches its landmark within 10 s; no spinner or skeleton without an exit | every request answers within its timeout; no job stays running |
  | Never a loop | no request or OS prompt repeats without a user action (proxy count, permission log) | no request repeats without a user action (HAR / `page.on('request')` count); no render loop | no retry without backoff; no job re-enqueues itself |
  | Never a hang | over 500 ms or an ANR on a main flow (Perfetto / xctrace) | an interaction over 200 ms to next paint (INP), per `performance.md` | p95 within budget vs base |
  | Never raw technical text to a user | screen text has no status code or stack | same, plus no hydration-mismatch warning | error bodies carry a code and a message, never a stack |
  | Never lose user input | draft survives background / process death | unsaved changes survive refresh or are guarded; a failed save keeps the form; a save actually persists (reload and read back) | a write either commits fully or not at all |
  | Never cross a trust boundary | data of another account never shown | another role or tenant gets 403 / 404, never data; user content never executes (`security.md`) | IDOR: another tenant's id returns 403 / 404 |
  | Memory returns to baseline | after a flow repeated 10× | heap after the flow repeated 10× (DevTools / CDP heap) | RSS steady over a soak |
  | Every side effect exactly once | event, e-mail, push, charge, write (oracle: their side) | same | same request twice = one effect (idempotency) |

Then scan `references/bug-patterns.md`: for each pattern that could apply, add the variable, state
pair or invariant that would catch it.

### 3. Pick the procedures

Hand-written cases cover what someone thought of. Choose, per target, the procedures that let a
machine generate the cases or check the tests. Recipes in `references/procedures.md`. Write the
choice into `plan.md` under `## Procedures`, one line each with the invariant it checks, and one
line for each obvious candidate you skip, with why.

| Target is… | Procedures |
|---|---|
| a pure function: parser, mapper, payload builder, money maths, routing | P2 property + small-scope exhaustive; P8 metamorphic; P3 Stryker on the module |
| code that reads outside data: deep links, push payloads, CMS fields, HTML descriptions, webhooks | P1 fuzz with the never-crash / never-impossible invariant |
| a state machine: session, cart, identity, queue, boot, lifecycle | model-based command sequences with faults; P6 deterministic simulation (fake clock, `fc.scheduler`); P8 relations |
| a third-party integration or our own API | fault matrix on the real system through the proxy (P7); P4 contract against the real sandbox or schema; wire oracle on every request |
| a UI flow | exploratory tours and attacks; e2e on a release-like build, recorded; a11y check; P5 screenshot baselines when layout can shift |
| anything with login, roles, tenants, or user content rendered back | authz matrix (role × resource × action); P1 fuzz with the injection corpus; session attacks (`security.md`) |
| an existing test suite, CI job, or a test added in this change | stability pass (repeat, shuffled order, zero retries, parallel); P3 on what it claims to cover |
| persisted state, migration, upgrade | generated persisted states from the schema (old versions' shapes too) + one real upgrade install |
| a rewrite or a dependency swap with the same behaviour (BFF, GraphQL client, SDK bump) | P9 shadow diff of recorded traffic, old vs new; P5 golden master of outputs |
| a whole app before release | all the default app charters (step 4) + seeded monkey and soak + P7 network chaos + P5 baselines + perf and motion |
| a backend under load or with jobs | load test, idempotency (same request twice), P6 for retries and timeouts, P9 against the old version |

The procedures: P1 fuzz, P2 property, P3 mutation, P4 contract, P5 golden master or snapshot,
P6 deterministic simulation, P7 chaos or fault injection, P8 metamorphic, P9 shadow,
P10 differential, P11 authz matrix. Extras:
exploratory tours and attacks (Whittaker), seeded monkey and soak, accessibility rules,
LLM-written tests kept only when they kill a mutant or find a bug. Generative runs are seeded.
Every failure is shrunk, recorded with its seed, filed as `B#` and kept as a fixed regression case.

### 4. Rank risk and write charters

Score each area likelihood × impact (H/M/L). Likelihood rises with new code, shared code touched,
state and lifecycle, concurrency, an external dependency, a past bug in the area, a dependency
bump. Impact rises with money, data loss, silent failure (nobody notices), every user affected
(launch, onboarding), a stuck state with no way out, anything that loops (battery, requests,
prompts), checkout, something hard to roll back (mobile release, sent e-mail, charged card), a
crash already seen in production. Silent failures rank high even when rare.

```
### C<n>: <name>     risk: H|M|L   timebox: 30–90 min   platform: android|ios|both|web|api
Explore <target>
with <resources: data, faults, tools, states>
to discover <the information / risk we're after>
Hypothesis: <steady state that must hold while we vary things>          (chaos style)
Variations: <concrete list, from attacks.md, the research and the model>
Oracles: <crash buffer, landmark, wire, dashboard, DB, perf metric>
Mutations: <deliberate breaks that must show on those oracles; at least one>
Procedures: <P# runs this charter uses, or "none: why">
```

Change scope: 3–8 charters plus a blast-radius regression charter. App or service scope, the
standard set: keep the rows that apply to the platform, and add the code only this app, brand or
tenant runs (per-brand folders, tenant overrides), which is least tested.

The critical path is the flow that earns the money or holds the user's work: search → list →
detail → cart → checkout in a shop; open → edit → save → publish in an editor or admin portal; the
main write endpoint and its consumers in a service. Name it in `plan.md`.

| Charter | Platform | Tours / attacks / procedures |
|---|---|---|
| Open bugs and repros from the last session on this target | all | rerun the `bugs/` repros first |
| Critical path, every role and login state (guest, signed in, each role) | all | Money, Landmark |
| Boot under failure while online (5xx, TLS, timeout on the config or settings calls) | all | P7, never-loop invariant |
| Worst-case data on every screen that renders outside data (catalogue, CMS, merchant content) | mobile, web | data attacks, P1 on the renderers, P5 |
| Network faults on each integration (offline, 5xx, slow, 429, malformed) | all | P7, Release It! |
| Contract: every operation the client sends vs the live schema or response | all | P4 |
| Security: authz matrix, session, injection on user content, secrets in the bundle | all | `security.md`, P1 injection corpus |
| Stability of the existing suite: repeat, shuffle, parallel, zero retries | all | step 6b |
| Accessibility: names, selected state, target size, keyboard, focus | mobile, web | a11y rules, axe |
| Performance (step 7) and motion | all | USE, baselines |
| First launch × every permission answer (allow, deny, deny twice), both OSes | mobile | Saboteur, Rained-Out |
| Lifecycle: background and resume, process death, don't keep activities, trim memory, rotation, dark mode, largest text | mobile | Saboteur, Obsessive-Compulsive, P5 at the largest text size |
| Soak 30–60 min + seeded monkey, memory sampled | mobile, web | All-Nighter |
| Upgrade over the store build's persisted data | mobile | FedEx |
| Navigation and session: deep URL, refresh mid-flow, back and forward, two tabs, session expiry mid-form | web | `web.md`, Rained-Out |
| Browsers × viewports: Chrome, Safari, Firefox × mobile, desktop, zoom 200% | web | P5 per browser |
| Stale deploy: an open tab on the old build after a deploy (lazy chunk 404, cached assets) | web | Saboteur |
| Idempotency, concurrency (two writers, optimistic locking), pagination boundaries | api | `api-backend.md` |
| Old clients: previous app and frontend versions against the new API | api | P4, P9 |
| Jobs: runs twice, out of order, fails halfway | api | P6, P7 |

Too broad ("test the CRM integration") becomes a stroll; too narrow ("tap button X") is a test
case. High risk first. Then the checklist at the top of `plan.md`: a research line, one line per
charter with one sub-line per variation and at least one mutation sub-line, one line per
invariant, a procedures line, a perf line and the gate:

```
### Progress
Commit: <sha>   Updated: <time>
Next: C2 / open from push while logged out

### Checklist
- [x] RESEARCH 6 findings (SDK 1.2.4 changelog, linked ticket, web payloads), see ## Research
- [ ] C1 Opened App: exactly once per open (H)
  - [x] cold start: 1 event on profile timeline (evidence/c1-cold/)
  - [!] warm resume: 2 events -> B1 (tests/bugs/opened-app-twice.e2e.ts, red)
  - [ ] open from push
  - [-] open from deep link: skipped, no link configured on staging (ask PO)
  - [ ] mutation: re-add the AppState 'active' track -> oracle shows 2 events; revert -> 1
  - [ ] stability: C1 tests × 10, shuffled, 0 retries -> 10 of 10 green
- [ ] INV Never: event on a profile without email
- [ ] FAULTS matrix cells resolved (CRM × 6 faults, commerce API × 6), see ## Fault matrix
- [ ] SEC authz matrix (3 roles × 4 resources), injection corpus on 2 rich-text fields, bundle secrets
- [ ] PROC P2 deepLinkRoutes property + P3 Stryker (score, survivors explained); P1 push payload fuzz 50k
- [ ] PERF cold start + CRM requests at launch vs base build (SDK bumped on launch path)
- [ ] GATE research + integration + mutation + stability per charter + faults + security + procedures + perf resolved, mutations reverted
- [ ] HARVEST repros, properties, contracts, baselines in the project suite and its CI tiers (step 10)
```

Markers: `[ ]` todo, `[x]` pass (+ observation + evidence path), `[!]` bug (+ B# + repro test),
`[-]` skipped (+ why). A pass that wasn't fully real says how it was done: `[x] simulated`,
`[x] GraphQL app only`, `[x] API, not UI`. A charter is ticked only when every sub-line is
resolved, its mutation and stability run included. `PERF` and `SEC` are done or `[-]` with the
reason; never left open.

Show the `## Premise` table first, then the `## Feature map` rows without a charter, then the plan
as a compact table (`C# | target | risk | discover | procedures`), and wait for the go.

### 5. Hunt: run the sessions

Per charter, in `session-<n>.md`:

```
Charter: C<n>    Start: <time>    Build/commit: <sha>    Env: <device/browser/env>
Tried:        <variation> -> <observation>          (one line each)
Mutations:    <break> -> red on <oracle>; reverted -> green
Stability:    <command> × <n>, shuffled, retries 0 -> <n>/<n> green | flaky: <test> <k>/<n> -> B<n>
Bugs:         B<n> <title> | steps | expected vs actual | evidence | repro test
Seeds:        <procedure> seed <n> events <n> -> <result>
Questions:    <ambiguities for the user / PO>
Not covered:  <what you couldn't try, and why>
New ideas:    <charters this session suggested>
```

- **Write through.** After each variation, update its marker and the `Next:` line in `plan.md`
  before the next one. Batching "for later" is what compaction eats.
- **Integration, not simulation.** Drive the real build against real dependencies with your device
  tool or e2e runner (setup and harnesses: the platform reference). Findings come from runtime
  behaviour, not from reading code.
- **Watch for crashes the whole session**, not only at the end. Clear the crash buffer before each
  variation (`adb logcat -b crash -c`) and read it after (`-d`); on iOS list `.ips` files newer than
  the variation's start. A release-build JS error on Android shows as
  `com.facebook.react.common.JavascriptException`.
- **Stuck counts like a crash**: no landmark within its timeout, a splash that never leaves, a
  prompt or request repeating without a user action. Count the repeats over 60 s as evidence.
- **Observe beyond the UI**: device logs, network traffic, the external system's own view.
  Something slightly off (a flicker, an off-by-one, an extra request) gets written down and chased.
- **Random runs are reproducible or worthless.** Every generator, fuzzer and monkey run has a seed,
  recorded with any failure (monkey: `-s <seed> -p <pkg> --throttle 300 --pct-syskeys 0`). Don't
  trust an autonomous explorer's findings as they come: models invent bugs. A finding counts once
  you reproduce it on video at the SHA.
- **Every bug becomes a failing repro test** in the test project's `bugs/` folder, with a comment on
  what was found, on which build and device, and where the evidence is. It goes green when fixed
  and stays as the regression test.
- Evidence for every bug and every pass (the captured request, the dashboard entry, the log).
- adb wedges under heavy polling, and a looping app makes it worse:
  `adb kill-server && adb start-server`.

### 6. Mutation pass, for every charter

A green oracle means nothing until you've seen it go red. Each charter gets at least one mutation;
each H-risk invariant and each fix in the change gets its own. Break it on purpose and rerun the
real flow (the e2e test where there is one):

- code: revert the fix or remove the key line (drop the SDK argument, rename the key, re-add the
  duplicate listener), rebuild, run. Check which build is running first (`mobile.md`): a release
  build ignores the dev server, so every source mutant "survives".
- input or state: the real case that would break it (account without email, a value added after
  the code was written, upgrade over old data, second init, logged out instead of in).
- environment: make the dependency fail through the proxy (block the host, map-local a 429 or
  500, slow it, edit the response at a breakpoint).

An oracle that reads the app's own state can't see what the app lost on the way. For "no request",
"no retry" or "stops after N", count the requests on the wire while the fault comes from the
network layer: the proxy returns a real HTTP status. A stub inside the code under test doesn't
count.

The oracle must show the failure, for the reason the mutation claims (a red from another rule is a
MISS). If it stays green the oracle is blind: find a better one before trusting any pass it gave.
Revert (`git diff` shows only intended changes), rebuild, confirm green. Record both runs. For pure
modules, P3 Stryker checks the unit and property suite (procedures.md).

- **Finish the charter before fixing.** Fixing mid-session loses the thread.
- **A fix is a new change.** Rerun the failed variation, then its neighbours, then the blast-radius
  charter of whatever the fix touched. Most "it came back in round 7" bugs came from the round-6
  fix.
- **The fix loop** (fail → fix → fail → fix → pass → stop): after each fix round, rerun every H-risk
  charter, not only the one that failed, and rerun the fresh-eyes pass (step 1a) on the new diff.
  Stop when a full round finds nothing new and fresh eyes add nothing. After 5 rounds without that,
  stop and report that it did not converge, and what keeps coming back.

### 6b. Stability pass, for every charter

The mutation pass shows the oracle can go red; this shows it goes red only for a reason. Run the
charter's tests on unchanged code with retries off: at least 10 times (20 for H-risk), in shuffled
order, in parallel at the worker count CI uses, from a clean state each time. Commands per runner:
`references/procedures.md` (Stability).

- Every run green, or the test is flaky. A flake is a bug `B#` with its pass rate (`7 of 10`), the seed
  or order that failed, and the trace. Find which side is flaky before touching the test:
  - the product (a race, an order dependency, a timer, a late response overwriting newer state):
    a real intermittent bug users hit too; it outranks the test's problem;
  - the test (shared data between tests, a sleep instead of a wait on a landmark, a locator that
    matches twice, state leaking between workers, a clock or locale assumption);
  - the environment (a shared backend other people write to, rate limits, a slow cold start). Note
    it; an environment flake on the MR gate means that check belongs in a later CI tier.
- Never add a retry, a longer timeout or a `sleep` to make it green. A retry is allowed only as a
  reporting tool (`--fail-on-flaky-tests` style: run it again to label it flaky, still fail).
- A flaky test whose fix isn't ready is quarantined: marked, listed in `plan.md` with its `B#`, run
  in a separate job that reports but doesn't gate. Never deleted, never left silently skipped.
- Existing suite in scope (a CI job, a test folder the change touches): run the same pass on it and
  report its flake rate as a baseline.

### 7. Performance and motion

Change scope: measure when the change touches start, init or the first screen; adds or bumps an
SDK or native dependency; adds network calls, polling, retries or batching; runs work on a hot path
(scroll, render, every screen view); changes lists, images, caching or payload size; touches
queries, migrations or jobs; grows the bundle. Otherwise `PERF [-]` with the reason. App scope:
always.

Release-like build only; base vs candidate on the same device and data; at least 3 runs, median and
spread. Commands, budgets and the motion standards: `references/performance.md`.

| Platform | Metric | Budget |
|---|---|---|
| all | Time to content on the critical path's screens and responses | 1 s keeps flow (Nielsen); ≥ 10% over base is a bug |
| all | Requests per flow, duplicates, idle traffic | no duplicates, nothing while idle |
| all | Memory over a repeated flow | back to baseline; steady growth = leak |
| mobile | Cold start to interactive landmark | Android excessive ≥ 5 s cold, ≥ 2 s warm; Apple first frame ≤ 400 ms goal; never ≥ 10% worse than base |
| mobile | Frames while scrolling, gallery, transitions | slow > 16 ms, frozen > 700 ms; iOS hitch rate ≤ 10 ms/s good |
| mobile | Hangs and ANR on main flows | hang > 500 ms (Apple), ANR at 5 s input (Android) |
| web | Core Web Vitals, p75 | LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1 (web.dev "good"); never ≥ 10% worse than base |
| web | JS shipped for the first route, total bundle | the project's budget; without one, any growth over base is explained in `plan.md` |
| api | Latency and errors under the same load as base | p95 and p99 not ≥ 10% worse; error rate not higher; no new N+1 |

Avoid Gregg's anti-methods: measuring what a familiar tool shows instead of what matters
(streetlight), changing things until the number moves (random change), blaming the network or the
device without evidence. Emulator and simulator numbers are relative only; a budget verdict needs
a real device. A regression beyond the noise, a new duplicate request or memory growth is a bug
`B#` with the numbers as evidence.

**Motion pass** (standards in `performance.md`): for each animation in scope, check the frequency
gate first (should it animate at all), then duration, easing or spring config, transform and
opacity only, UI-thread rules, interruptibility (tap again, grab mid-way), gestures (1:1 tracking
while the finger is down, a velocity-seeded spring on release, dismiss by distance or flick,
linked values), choreography when several elements move together, haptics, reduced motion and the
largest text size. Run it on a release build on the slowest supported device, recorded and stepped
frame by frame, with the code read at `file:line`. Report a `Before | After | Why` table, a verdict
by impact tier, and Block or Approve. A dropped frame in a transition is also a performance bug.

### 8. Gate

Don't commit, don't propose a commit, don't call it done, Ready for Test or release-ready until:
`RESEARCH` is ticked; every H-risk charter and every invariant is resolved by integration runs;
every charter's mutation ran red then green and all mutations are reverted; every charter's
stability pass is all green with retries off, or each flake is a `B#` in quarantine; every
fault-matrix cell is resolved; `SEC` is resolved; each pure module in scope has a Stryker score with
survivors killed or explained; the chosen procedures ran (seeds recorded); `PERF` is measured or
justified `[-]`; every open bug has a red repro test; the `GATE` line is ticked. Unit tests passing
doesn't open the gate. If it can't be reached (no device, no account), say exactly what is
unverified and let the user decide. Never commit on your own initiative.

### 9. Debrief

Re-read `plan.md` and the session files, never from memory. Report:

1. Signals → charters: which production crashes and earlier bugs were reproduced, which not and why.
2. Coverage: `C# | risk | platform | integration (done/partial/skipped) | mutation (red→green / not run) | stability (n/n) | procedures | bugs | note`.
   Also count in the unit the reader thinks in: screens tested per app, cases per platform. Mark
   each claim with how sure you are: 1 someone said so, 2 pointed at the line, 3 walked the
   failure, 4 ran it, 5 reproduced it in the app. Only 4–5 count as verified. Anything at 1–3 is
   "not verified" in the verdict. Start with the `## Premise` table: which claims held and which
   didn't.
3. Bugs, worst first: severity, repro test, evidence, suspected area (not a guessed cause). Flakes
   listed with pass rate and which side (product, test, environment).
4. Performance against base and budget, or why not needed; motion findings.
5. **Not covered and why** (no device, no account, no production data), plainly: this is residual
   risk. Add what covers it instead, if anything (unit tests, the same package on another app,
   "same on main").
6. Decisions you took where the spec left a choice, for the PO to confirm or change. Keep them as
   you go in `decisions.tsv` in the test-session dir (the `decision-log` skill), and end the reply
   with its Attention section.
7. Found on the way, not caused by the target (committed tokens, tests already failing on main).
8. Where each change is: branch, MR, deployed env, and what did not ship anywhere.
9. How to rerun: fixture apps per platform, how to sign in (where credentials live, never the
   secret), cache waits, traps (which app type works).
10. What the run left in the project's suite (step 10) and which CI tier runs each piece.
11. Verdict: ready, ready with known risks, or not ready.

A shared report is rebuilt from `plan.md` on every update, headline numbers, bug table and next
steps included. Adding a new section while the old figures stay is how a report ends up saying "83
crashes" after the fix.

Stop when every H-risk charter is done, every invariant held across its variations, every mutation
was caught, the last pass over each H-risk area found nothing new, and the fresh-eyes pass (step
1a) added nothing. Stop because the model is covered, not because enough rounds have passed.

### 10. Harvest

Two harvests: one into the project, so its own suite catches the bug next time without this skill,
and one into the skill, so the next model does better.

**Into the project.** A session that leaves nothing behind has to be redone by hand next time. Move
into the project's suite, following its conventions:

- every repro test from `bugs/` (green once fixed, kept as regression);
- every property, fuzz harness and model-based test, with the failing seeds as fixed cases;
- the contract schemas (P4) and the recorded responses they were checked against;
- the screenshot and golden-master baselines (P5), with how to update them;
- the invariant helpers (crash, loop, console, authz oracles) as shared fixtures, so new tests get
  them for free.

Put each piece in the CI tier that fits its speed and determinism, and write the tier into
`plan.md`. If the project has no such job, propose it (don't edit CI on your own initiative):

| Tier | Runs | Must be |
|---|---|---|
| Every commit or MR (gate) | fast deterministic suites: unit, property with fixed seeds, contract, repros, screenshot diffs, a11y, e2e that don't depend on shared mutable data | stable (step 6b), minutes |
| After each deploy to test or staging | smoke of the critical path on the real system | real dependencies, short |
| Nightly or before release | full e2e on the real system, long fuzz and property runs with fresh seeds, Stryker, soak, perf vs base, the quarantined flakes | may be slow; failures filed as `B#` |

A check that needs the real system but is flaky there moves to a later tier; it doesn't get a
retry. The evidence rule holds in every tier: a test that only passes against a mock doesn't verify
anything.

**Into the skill.** For every bug a better model would have caught earlier, append a pattern to
`references/bug-patterns.md` (format in that file): the general shape, the instance, and the
variation, invariant or procedure that catches it. If research would have found it first (a
changelog, a doc), say so, so the next research pass looks there. Each run makes the next model
better, which is the point of the loop.
