# Sources: books and the numbers wreck-it uses

Every threshold below was checked against its primary source on 2026-10-29. Cite the source
when a number decides a verdict; re-check when a platform doc changes.

## Books: what each one contributes

| Book | Takeaway used here | Where in the skill |
|---|---|---|
| Elisabeth Hendrickson, *Explore It!* (Pragmatic, Feb 2013) | Charters ("Explore … with … to discover …"), variables, never/always invariants with oracles | step 4 charters |
| James Whittaker, *How to Break Software* (Addison-Wesley) | Attacks. UI: force every error message, overflow input buffers, repeat the same input, force invalid outputs, force refresh, too many / too few items in a data structure, features that share data. System: fill the file system, busy/unavailable media, corrupt file contents, exhaust memory, inject network faults | `attacks.md` |
| James Whittaker, *Exploratory Software Testing* (Addison-Wesley, Aug 2009) | Tours. Money (what customers pay for), Landmark (hop between key features), Back Alley (least used features), Obsessive-Compulsive (repeat an action), All-Nighter (never close the app: soak), Saboteur (take resources away), Rained-Out (cancel mid-operation), FedEx (follow one piece of data through every screen) | charter seeds, `attacks.md` |
| Michael Nygard, *Release It!* 2nd ed. (Pragmatic, Jan 2018) | Stability antipatterns: Integration Points, Chain Reactions, Cascading Failures, Users, Blocked Threads, Self-Denial Attacks, Scaling Effects, Unbalanced Capacities, Dogpile, Force Multiplier, Slow Responses, Unbounded Result Sets. Patterns: Timeouts, Circuit Breaker, Bulkheads, Steady State, Fail Fast, Let It Crash, Handshaking, Test Harnesses, Shed Load, Back Pressure, Governor | fault matrix per integration, `attacks.md` |
| Casey Rosenthal & Nora Jones, *Chaos Engineering* (O'Reilly 2020); principlesofchaos.org | Hypothesis around steady state, vary real-world events, run in production, automate continuously, minimise blast radius | P7, charter Hypothesis line |
| Brendan Gregg, *Systems Performance* 2nd ed. (Addison-Wesley 2020) | USE method: for every resource check Utilization, Saturation, Errors. Workload characterisation (who, why, what, how it changes). Anti-methods to avoid: streetlight, drunk man, random change, blame-someone-else, passive benchmarking | step 2 resources, `performance.md` |
| Ian Molyneaux, *The Art of Application Performance Testing* 2nd ed. (O'Reilly 2014) | Test types: baseline, load, stress, soak/stability, spike (list from a secondary summary, primary text not reachable) | `performance.md` test types |
| Callstack, *The Ultimate Guide to React Native Optimization* (2026 edition, New Architecture) | RN-specific: startup, dropped frames, re-renders, memory leaks, thread boundaries, bundle size | `performance.md` RN section |
| Emil Kowalski, skills `animate-expo` (+ `RECIPES.md`), `gestures`, `choreograph`, `review-animations` (github.com/emilkowalski/skills, checked 2026-11-09 at `715c1807`) | Motion: frequency gate, mobile durations, easing and Reanimated springs, UI-thread rules, gestures and interruption (track vs release phase, velocity-seeded springs, linked values, hold timing), choreography of several elements (stagger, exits, interruption), haptics, reduced motion, review report format (Before / After / Why, impact tiers, Block / Approve) | `performance.md` motion section |

## Platform thresholds

Android vitals (developer.android.com/topic/performance/vitals, Play Console help 9844486):
- Bad behaviour: user-perceived crash rate ≥ 1.09% of daily users overall, ≥ 8% on one device model;
  user-perceived ANR rate ≥ 0.47% overall, ≥ 8% on one device model.
- Excessive startup: cold ≥ 5 s, warm ≥ 2 s, hot ≥ 1.5 s (developer docs; Play Console help says hot ≥ 1 s).
- Slow frame > 16 ms; frozen frame > 700 ms. A session counts as slow at > 50% slow frames, frozen at > 0.1% frozen frames.
- ANR: no response to input within 5 s; foreground BroadcastReceiver 5 s; `startForeground` 5 s.

Apple (developer.apple.com/documentation/xcode, WWDC19 423, WWDC23 10248):
- Hang: tools report from 250 ms of main-run-loop unresponsiveness; 250–500 ms is a microhang,
  > 500 ms a proper hang; < ~100 ms feels instant.
- Hitch rate: ≤ 10 ms/s good, ≤ 25 warning, ≤ 50 critical, > 50 immediate attention.
- Launch: first frame within 400 ms is the goal; Organizer and MetricKit measure time to first frame.
- Launch watchdog (`0x8badf00d`, `scene-create`): no documented number, the example report shows ~20 s.
- The Crashes organizer leaves out watchdog, jetsam (memory) and thermal terminations: look for
  those in device logs, not only in crash dashboards.

Response-time models:
- Nielsen (1993): 0.1 s instant, 1 s keeps flow, 10 s keeps attention.
- RAIL: input handled within 50 ms, transition within 100 ms, an animation frame in 10 ms.
- "Doherty threshold 400 ms" is a later reading: Doherty & Thadani (IBM 1982) argue for sub-second
  responses with a 0.3 s example. Don't cite 400 ms as theirs.

Web (web.dev/articles/vitals; INP replaced FID as a Core Web Vital in March 2024):
- "Good" at the 75th percentile of page loads: LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1.

## Tool facts (checked 2026-10-29)

- `adb shell monkey -p <pkg> -s <seed> --throttle <ms> -v <count>`: same seed, same event sequence.
  `--pct-syskeys 0` keeps it from pressing Home/Back out of the app; `--ignore-crashes` keeps going.
- `adb shell am send-trim-memory <pkg> HIDDEN|RUNNING_MODERATE|BACKGROUND|RUNNING_LOW|MODERATE|RUNNING_CRITICAL|COMPLETE`.
- Process death: `am kill <pkg>` only kills *background* processes, so send the app Home first.
  `am force-stop` is a user kill, not a process death.
- Don't keep activities: `adb shell settings put global always_finish_activities 1` (0 to restore).
- `adb logcat -b crash` holds fatal Java/Kotlin exceptions (a release-build JS error appears as
  `com.facebook.react.common.JavascriptException`) and native crash summaries.
- iOS simulator memory warning: menu only (Simulator > Debug/Hardware > Simulate Memory Warning), no simctl command.
- iOS simulator crash reports: `~/Library/Logs/DiagnosticReports/*.ips`, later moved to `Retired/`.
- iOS device crash logs: `xcrun devicectl device info files --device <id> --domain-type systemCrashLogs`,
  then `xcrun devicectl device copy from … --domain-type systemCrashLogs --source <file> --destination <path>`.
- Xcode 27 `xctrace` templates: App Launch, Time Profiler, Animation Hitches, Allocations, Leaks.
  Hangs is an instrument, not a template.
- React Native DevTools: Performance panel since RN 0.83 (JS, React tracks, network, user timings);
  Memory panel takes heap snapshots. `PerformanceObserver` works in production builds;
  `performance.rnStartupTiming` gives startup marks.
- Flashlight (bamlab): Android only for practical use (iOS is a POC); last tagged release 2024-07.
- Playwright 1.64 (read from the installed CLI, 2026-11-06): `--repeat-each`, `--retries`,
  `--fail-on-flaky-tests`, `--last-failed`, `--only-changed`; `-u, --update-snapshots
  [all|changed|missing|none]`; `toHaveScreenshot({ animations: 'disabled' })`.
- Vitest 4.1 (same check): `--sequence.shuffle`, `--sequence.seed`, `--retry`; per-test `repeats`.
- `bun audit` exists in bun 1.3.

## Beyond the pyramid (P1–P9)

The procedures in `procedures.md` (P1–P9) rest on these primary sources, retrieved 2026-10-29:

| Procedure | Primary source |
|---|---|
| Pyramid and its blind spot | Cohn, *Succeeding with Agile* (2009); Vocke, *The Practical Test Pyramid* (martinfowler.com 2018); *Software Engineering at Google* ch. 11 (80/15/5 as "a very rough guideline") |
| P1 Fuzz | Miller, Fredriksen & So, CACM 1990 (25–33% of UNIX utilities crashed); go.dev/doc/security/fuzz; OSS-Fuzz README; Google Security Blog, Nov 2024 (AI-written harnesses, CVE-2024-9143) |
| P2 Property | Claessen & Hughes, QuickCheck, ICFP 2000; Hughes, *Experiences with QuickCheck* (2016); hypothesis.works; fast-check.dev |
| P3 Mutation | pitest.org; Jia & Harman, IEEE TSE 2011; Petrović et al., *Practical Mutation Testing at Scale* (2021) and *Does mutation testing improve testing practices?* (ICSE 2021) |
| P4 Contract | Robinson, *Consumer-Driven Contracts* (2006); docs.pact.io (can-i-deploy) |
| P5 Golden master | Feathers, characterization testing; approvaltests.com; jestjs.io snapshot docs; playwright.dev visual comparisons |
| P6 Simulation | FoundationDB *Simulation and Testing*; Wilson, Strange Loop 2014; TigerBeetle VOPR docs |
| P7 Chaos | principlesofchaos.org; Basiri et al., IEEE Software 2016; AWS FIS docs; github.com/Shopify/toxiproxy |
| P8 Metamorphic | Chen, Cheung & Yiu, HKUST-CS98-01 (1998); Le, Afshari & Su, EMI, PLDI 2014 (147 GCC/LLVM bugs) |
| P9 Shadow | Twitter Engineering, *Diffy* (2015); GitHub, *Move Fast and Fix Things* (2015, Scientist, 1% → 100%); istio.io mirroring |
| LLM tests | Alshahwan et al. (Meta), TestGen-LLM, FSE 2024 (75% built, 57% passed reliably, 25% raised coverage) |
| A11y rules | github.com/dequelabs/axe-core (about 57% of WCAG issues found automatically) |

Don't cite the "100× cost to fix in production" figure: Bossavit traced it to 1981 IBM course
notes, and Menzies et al. (2016, 171 projects) found no evidence for the delayed-issue effect.
