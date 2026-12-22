# Procedures: let the machine write the cases, and test the tests

A person (or agent) writing cases by hand writes the cases they already thought of. These
procedures generate inputs, orders, timings, faults and traffic instead, check an invariant on
every one, shrink a failure to the smallest case that still fails, or check whether the tests
would notice a bug at all. They find what the model forgot. The integration run (evidence rule)
still verifies the feature on the real system.

Pick by kind of target (`hunt.md` step 3), not all of them every time. Background and numbers:
`sources.md`.

| # | Procedure | Who writes the cases | Catches | Effort |
|---|---|---|---|---|
| P1 | Fuzz | a generator mutating inputs | crashes, hangs, impossible results in code reading outside data | medium |
| P2 | Property-based | random inputs vs your rule | edge cases in logic: totals, rounding, state | low |
| P3 | Mutation | planted bugs | tests that would not notice a bug | medium |
| P4 | Contract | the consumer's recorded needs | a provider change breaking a consumer, before deploy | medium |
| P5 | Golden master / snapshot / screenshot | today's output as baseline | any unreviewed change in output or layout | low |
| P6 | Deterministic simulation | one seed for time, IO and randomness | races, retries, timeouts, replayable | high |
| P7 | Chaos / fault injection | real faults on real infrastructure | missing timeouts, bulkheads, retry storms, stuck states | medium |
| P8 | Metamorphic | relations between two runs | wrong answers where nobody knows the right one | low |
| P9 | Shadow | real traffic to old and new | behaviour differences in a rewrite or swap | medium |
| P10 | Differential | generated inputs through two implementations | drift in a rewrite, migration or client/server parity | low |
| P11 | Authz matrix | the router's route list × actors | a route that skips the check its siblings make (IDOR) | medium |

## Oracles: intent, not internals

Assert what the customer or the other system sees: "the cart total equals the sum of its lines",
"the marketing profile has the email", "no request carries `external_id`". Not "the reducer set
`isLoading` to false". An internal oracle passes when the implementation is consistently wrong
and breaks on every refactor. Write each invariant once as a function and reuse it in the
property test, the model-based test and the e2e test.

## P1 Fuzz

For code that reads data we don't control: deep links and universal links, push payloads
(Firebase, marketing SDKs), commerce metafields and HTML descriptions rendered in the app,
CMS or settings JSON from the backend, webhook bodies on a backend, coupon codes typed by shoppers.

Write a harness: one entry point, one statement of what must never happen (throws other than a
clean rejection, a route to an undefined screen, a negative price, a render that throws).

```ts
import fc from 'fast-check';
// never throws, always resolves to a known route or the fallback
fc.assert(
  fc.property(fc.oneof(fc.webUrl({ withQueryParameters: true, withFragments: true }),
                       fc.string({ unit: 'binary', maxLength: 300 }),
                       fc.constantFrom('<scheme>://product/%%%', '<scheme>://', '<scheme>://collection/')),
    (url) => { const r = resolveDeepLink(url); return KNOWN_ROUTES.has(r.name); }),
  { seed: Number(process.env.SEED ?? Date.now()), numRuns: 50_000 },
);
```

- Seed the corpus with real inputs: links from the marketing team, payloads captured on the proxy,
  metafields pulled from the store. Mutate from those (`fc.constantFrom(...real).chain(mutate)`).
- Wherever the input is later rendered or used in a URL, query or file path, add the injection
  corpus from `security.md` to the generator, and add "never executes" to the invariant.
- fast-check is random, not coverage-guided; for JS that is usually enough at 10⁴–10⁵ runs. A
  coverage-guided JS fuzzer exists (Jazzer.js): check that it is still maintained before using it.
- On the device: open each fuzzed deep link with your device tool or `xcrun simctl openurl` and
  push each fuzzed payload with `xcrun simctl push`, crash buffer watched. Keep the device run to
  the shrunk failures and a sample; the volume runs in jest.
- Long fuzz runs belong in the background or a nightly job, not on every commit.

## P2 Property-based (fast-check)

For parsers, mappers, payload builders, price / discount maths, URL and deep-link routing.

```ts
fc.assert(
  fc.property(fc.webUrl(), fc.option(fc.string()), (url, key) => {
    const out = sanitizeCartId(key ? `${url}?key=${key}` : url);
    return !out.includes('key=');
  }),
  { seed: Number(process.env.SEED ?? Date.now()), numRuns: 1000 },
);
```

- Properties that work without knowing the answer: round trip (`parse(format(x)) == x`),
  invariant (never contains a secret, total ≥ 0), idempotence (`f(f(x)) == f(x)`), equivalence
  with a simpler reference implementation, and the metamorphic relations of P8.
- Generators from the real schema, not toy ones: money as strings, global ids, unicode names,
  empty and missing optionals, very long lists. Persisted state: generate from the store's
  schema, including the shapes old app versions wrote.
- Print the seed on failure; fast-check prints the shrunk counterexample. Save it as a plain
  regression case with the seed in its name.

### Model-based (fc.commands)

For state machines: boot, session / login / logout, cart, wishlist, SDK identity, queues.
A simple model (plain object) next to the real system; each command has `check(model)` (may it
run now?) and `run(model, real)` (apply to both, compare intent oracles). fast-check generates
command sequences, so it finds orders nobody wrote: logout during add-to-cart, login twice,
switch account while a request is pending. Docs: https://fast-check.dev/docs/advanced/model-based-testing/

### Small-scope exhaustive

Most bugs show up on small inputs (small scope hypothesis). When the domain is small (states ×
events, 0–3 cart lines × 0–2 discounts, each flag on / off), enumerate all of it instead of
sampling: a loop over the cross product, or `fc.constantFrom` with `numRuns` ≥ the product.
The state × event table from the model is the input.

### Swarm

Randomly switch whole features or commands off per run (only logged-out commands, no discount
commands…). Uniform random sequences rarely reach deep states because common commands crowd
them out; swarm runs do (Groce et al., ISSTA 2012).

## P3 Mutation testing

Two levels, both required where they apply:

- **Oracle mutation by hand** (`hunt.md` step 6), for every charter: checks the integration
  oracles on the real system.
- **Stryker** for pure modules in scope: checks the unit / property suite.

```bash
bunx stryker run --mutate 'src/libs/helper/deepLinkRoutes.ts' --testRunner jest
```

Run it on the files the change touches, not the repo. Report the score. Each surviving mutant
gets a new property that kills it or a one-line reason it is equivalent. Coverage says which
lines ran; a surviving mutant says which line could be wrong without any test noticing. Mutant
states: https://stryker-mutator.io/docs/mutation-testing-elements/mutant-states-and-metrics/

## P4 Contract

The consumer writes down what it needs; the provider checks itself against that before deploy.
Old app versions stay on phones for months, so the app's needs are a contract the backend and the
platform must keep.

- **A third-party GraphQL API (e.g. a commerce storefront API)**: the app's operations are the contract.
  Validate every document the app sends against the live schema of the API version it pins
  (introspect the version, then `bunx graphql-inspector validate '<documents glob>' <schema>`, or
  rerun codegen against the fresh schema). A deprecated or removed field fails here, not on a
  phone. Check the pinned version's deprecation date in the vendor's release notes.
- **Your own backend (BFF, review, wishlist, settings services)**: for each endpoint the
  app calls, write the shape the app relies on (a zod schema of the fields it reads, not the
  whole response). Check it against (a) every response captured on the proxy during the e2e runs and
  (b) the provider's OpenAPI if there is one (Schemathesis for property-based checks of the API
  itself). A 404 or a missing field on an endpoint the app calls is a contract break.
- Between two teams with separate release trains, Pact + `can-i-deploy` is the full
  version; propose it, don't build it alone.

## P5 Golden master, snapshot, screenshot baselines

Save today's output as the approved baseline; when it changes, a person reviews the difference.

- **Characterization before refactor**: run the old mapper / payload builder over a few hundred
  recorded inputs (catalogue payloads, carts), approve the output, refactor until it matches.
- **Screenshot baselines (mobile)**: capture the main screens (home, PLP, PDP, cart, sign-in,
  checkout entry) × brand × light / dark × default and largest text size (iOS AX5, Android
  font_scale 2.0) on a fixed device and data set. `xcrun simctl io booted screenshot`,
  `adb exec-out screencap -p`; mask the status bar; compare with odiff (npm `odiff-bin`) or pixelmatch and
  review every diff. Clipped text, an overlapping button or a hidden action at AX5 shows here
  without anyone writing an assertion for it.
- **Web**: Playwright `toHaveScreenshot()`, run inside one pinned Docker image (fonts and
  rendering differ between macOS, Linux and CI otherwise); mask dates, profile pictures and anything
  random; disable animations (`animations: 'disabled'`). Update baselines with
  `--update-snapshots` in a reviewed commit, never in CI.
- Rules: review every diff, never "update all"; keep snapshots small enough to read; baselines
  move with the OS and fonts, so pin the simulator runtime and note it.

## P6 Deterministic simulation

For races and timing: two requests resolving in either order, a timer firing during a
transition, AppState changes while a fetch is pending, retry and backoff logic, boot sequences.
`fc.scheduler()` wraps promises and lets fast-check choose the resolution order; a fake clock
(`jest.useFakeTimers`, `@sinonjs/fake-timers`) controls time. Same seed, same run: a flaky race
becomes a reproducible failure. Works only where IO sits behind an injectable boundary; when it
doesn't, note it as a design finding.

```ts
for (let seed = 1; seed <= 10_000; seed++) {
  const world = simulatedWorld(seed);           // fake clock, network, storage
  await boot(world);
  if (world.net.count('/settings') > 3) report(seed);   // rule: bounded retries with backoff
}
```

No fixed waits anywhere in these tests: a `sleep`, `waitForTimeout` or `new Promise(r => setTimeout(r, n))`
hides the race on a fast machine and flakes on a slow one. The gate rejects them in proof files unless
`proof.sleep_allowed` gives the file a reason. `sleep(0)` only yields and passes. Outside JS:
`testing/synctest` plus `go test -race` (Go; a file that imports synctest may call `time.Sleep`, which moves its
fake clock), Lincheck (JVM), Shuttle or Loom (Rust). A sleep on another mock clock (trio, anyio) goes in
`sleep_allowed` with that reason.

Background: FoundationDB simulates its whole cluster this way; TigerBeetle's VOPR replays any
failure from a seed plus a commit.

## P7 Chaos and fault injection

Hypothesis first: a steady state you can measure ("the app reaches home and the cart works")
that must hold while one real-world fault runs. Minimise the blast radius: staging, a test
device, one integration at a time.

Every boundary × every way it fails, written as the fault matrix in `plan.md`:

| boundary \ fault | timeout | 5xx | 429 | 4xx silent | malformed body | duplicate | slow (10 s) | offline → online | disk write fails |
|---|---|---|---|---|---|---|---|---|---|
| commerce API | | | | | | | | | |
| backend settings / config | | | | | | | | | |
| marketing SDK API | | | | | | | | | |

Each cell: expected behaviour + where it was checked, or `[-]` with why it can't happen.

- On the device: the proxy's block rule (down), map local (429 / 500 / malformed), throttle
  (slow), breakpoint (edit mid-flight), replay (duplicate). Recipes in `mobile.md`. Delete the rules afterwards. Airplane mode for offline.
- iPhone: Network Link Conditioner (Settings → Developer). Service to service: Toxiproxy between
  a staging client and the API (latency, timeouts, cut connections).
- In generative tests, inject faults randomly at the boundary (BUGGIFY:
  https://transactional.blog/simulation/buggify).
- Watch for: one integration's failure taking down a screen (missing bulkhead), retries without
  backoff (dogpile, self-denial), a spinner with no exit, raw error text, a late response
  overwriting newer state.
- Backend: kill one pod in a staging cluster and check readiness
  probes and client retries.

## P8 Metamorphic relations

When the exact expected output is unknown, compare two runs whose outputs must relate:
- a stricter filter never returns more products, and only products from the looser result;
- changing the sort order never changes which products appear;
- page 1 + page 2 equals one longer page;
- adding a line to the cart never lowers the subtotal;
- reordering cart lines leaves totals and the Started Checkout `Item Count` unchanged;
- the same flow logged in as A then B leaves nothing new on A;
- switching language and back restores the original payload;
- running a migration twice equals running it once.

## P9 Shadow diff

Send the same real traffic to the old and the new version and diff the answers; the old one
keeps serving. Use it for a rewrite or a swap that must not change behaviour: a backend endpoint
moved, a client library or SDK bump, a new search engine, a refactored mapper.

- Record: export the proxy session of a full e2e money flow as HAR (read-only requests only:
  stub or drop orders, payments, e-mails, pushes before mirroring anything).
- Replay each request to base twice and to candidate once. Fields that differ between the two
  base runs (timestamps, request ids, random order) are noise; mask them. A field that differs
  only in the candidate is a real change: explain or file it.
- App-level variant: run the same e2e flow on the base build and the candidate build and diff the
  captured request sets (count per host per flow, payload keys and values). An extra request, a
  dropped key or a changed value is a finding.
- Backend in production: Istio / Envoy mirroring, GitHub Scientist style experiments, ramped
  1% → 100%.

## P10 Differential

For a rewrite (v1 to v2, REST to GraphQL, a moved endpoint, a platform migration) or the same calculation in
two places (price on the client and on the server). Feed the same generated inputs (2,000 or more, from the P2
generators) through both, normalise what may differ (timestamps, ids, key order) and fail on any other
difference: discount order, rounding, a dropped field.

- Offline and in CI, unlike P9: no traffic, no production. The old side is `build.base` checked out in a
  worktree, the old service on staging, or the server's function called directly.
- Record `runs` and `against` in the technique. Agreement is not correctness: both sides can share a bug, so
  pair it with a P2 property for the rule itself.

## P11 Authz matrix from the router

For any change to a route, handler, middleware or permission check of an API with more than one user or
tenant. The route list comes from the router at the commit (the Express router stack, Fastify
`printRoutes`, Spring `RequestMappingHandlerMapping`, the framework's route table), never from the API docs: an
undocumented route is where the hole is.

- Actors: anon, each role, a user of tenant A and of tenant B, an expired session (`security.md`).
- One test per cell, generated from the two lists. Each denied cell asserts 401/403/404 and no payload from
  the other tenant; a new route without a cell fails the test, so the next route is covered too.
- Record `roles`, `routes`, `denied` and `routes_from`. Run against a local or staging server with test
  tenants, never production data.

## Extras

- **Accessibility rules**: mobile, from the device tool's accessibility tree: every
  interactive node has a name; selectable chips and tabs expose selected state; touch targets ≥
  44×44 pt (iOS) / 48×48 dp (Android); nothing important lost at the largest text size (P5). Web:
  `@axe-core/playwright` in the existing e2e run (finds about half of WCAG issues; the rest
  needs a person with a screen reader).
- **Seeded monkey and soak**: `attacks.md` (Endurance) and `mobile.md`.
- **LLM-written tests**: allowed, filtered like Meta's TestGen-LLM: a generated test stays only if
  it builds, passes 3 runs in a row, and kills a surviving mutant or reaches code nothing else
  covered. Otherwise delete it.
- **Formal models** (TLA+, Alloy): only for a protocol or concurrency design with many
  interleavings, before code. Rare; mention it when it fits.

## Stability (flake) runs

`hunt.md` step 6b. The same tests on unchanged code, retries off, many times, shuffled and in
parallel. Checked against Playwright 1.64 and Vitest 4.1; check the flags for other versions.

```bash
# Playwright: each test 10×, CI's worker count, no retries, flaky counts as a failure
bunx playwright test <files> --repeat-each=10 --retries=0 --workers=<CI count> --fail-on-flaky-tests
# Vitest: shuffled order with a recorded seed, each test repeated
bunx vitest run <files> --sequence.shuffle --sequence.seed=$SEED --retry=0   # + `repeats: 10` on the test
# Jest / anything else: loop the command, record which run failed
for i in $(seq 1 10); do <cmd> || echo "run $i failed"; done
# Mobile e2e: same flow 10× on the same device from a clean install / cleared data
```

- Shuffle and parallel find order and shared-state dependencies; repeat alone finds races and
  timing. Do all three.
- Look at the config before running: a `retries:` default, `workers: 1`, a global `timeout`
  raised far above the test's needs, or `test.describe.serial` are each a sign earlier flakes
  were covered up. List them in `## Signals`.
- Typical causes on the test side: a fixed `sleep` / `waitForTimeout`, a locator that matches
  two elements, data created by one test and read by another, a shared login reused across
  workers (give each worker its own session state), a real clock or locale, an animation still
  running. On the product side: a race between two responses, a late response overwriting
  newer state, an effect that runs twice. P6 makes a product race reproducible.
- Record per test: pass rate, failing seed / order, trace. Under 100% is a `B#`.

## Seeded hunts in the background

Run long property, model, fuzz and simulation runs while doing the manual charters:

```bash
for i in $(seq 1 50); do SEED=$RANDOM bun test path/to/prop.test.ts || echo "SEED=$SEED failed"; done
```

Every failure: shrink, write seed + counterexample in the session file, file it as `B#`, add it
as a fixed regression case.
