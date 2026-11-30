# Performance and motion: what to measure and how

Always base vs change, same device, same data, same build type, median of at least 3
runs. Timing from a release-like build only: Debug builds with Metro, dev menus or
React DevTools are several times slower and their deltas mean nothing.

Pick the metrics the change can move; don't measure everything.

| Change touches | Measure |
|---|---|
| App start, init, SDK added/bumped, providers in the root | cold start to first usable screen; requests fired during launch |
| A screen's data or render path | time to content on that screen; re-render count; JS/UI frame drops |
| Lists, images, scroll | dropped/janky frames while scrolling; memory after scrolling the list |
| Network: new calls, polling, retries, batching | requests and bytes per user flow; duplicates; calls while idle in background |
| Analytics on a hot path | requests per action; main-thread work per event |
| Bundle, assets, dependencies | JS bundle size; app download size |
| Queries, migrations, jobs | p50/p95 latency; query plan; rows scanned; job duration |

## Network (every platform): the proxy is the counter

The cheapest perf regression to catch and the most common: an extra or duplicated
request.

Clear the proxy session, run one flow (launch, open a product, add to cart), then count the
requests per host and read their sizes. With mitmproxy: `mitmdump -r flows.mitm -n --flow-detail 0`
and count by host; with Rockxy: `scripts/rockxy.py clear_session`, then `filter_flows '{"host":"<host>"}'`.

Count per flow and per host, base vs change. Batched SDKs (marketing, Segment) flush late:
wait for the flush or end with a sentinel event before counting. Leave the app in the
background for a minute and count again: anything firing while idle is suspect.

## Mobile

Startup
- iOS device: `xcrun xctrace record --template 'App Launch' --device <udid> --launch -- <path/to/App.app>`;
  read time to first frame in Instruments.
- iOS simulator (relative numbers only): release build, `xcrun simctl terminate booted <bundle>`,
  then time from `xcrun simctl launch booted <bundle>` to a home-screen landmark. An e2e
  test that waits for that landmark prints its duration: run it 3+ times per build.
- Android: `adb shell am start -W -S -n <package>/<activity>` prints `TotalTime` (cold
  start because `-S` force-stops first). Repeat, take the median.

Rendering and jank
- Android: `adb shell dumpsys gfxinfo <package> reset`, run the scroll/flow, then
  `adb shell dumpsys gfxinfo <package>` for janky frames % and frame percentiles.
  Perfetto (`adb shell perfetto` or ui.perfetto.dev) for a full trace.
- iOS: Instruments `Animation Hitches` / `Time Profiler` templates via `xctrace record`.
- React Native: the Perf Monitor overlay (JS and UI FPS) for a quick look; Hermes
  sampling profiler (start/stop from the dev menu, then pull the profile) for where JS
  time goes. React DevTools Profiler for re-render counts. These run in
  dev builds, so use them to find *where*, and release builds to measure *how much*.
  `profile-hermes` ships only with some CLI setups; check `react-native --help` before relying on it.

Memory
- Android: `adb shell dumpsys meminfo <package>`, TOTAL PSS before and after the flow.
- iOS simulator apps are host processes: `footprint <pid>` or `vmmap --summary <pid>`
  (pid from `xcrun simctl spawn booted launchctl list | grep <bundle>`). Device:
  Instruments `Allocations` / `Leaks`.
- Repeat the flow 5–10 times; memory that only grows is a leak.

Size
- JS bundle: build the release bundle for base and change with the project's runner
  (`react-native bundle --platform ios --dev false --entry-file index.js --bundle-output /tmp/x.jsbundle`)
  and compare bytes; `source-map-explorer` shows what grew.
- App: compare the archived `.ipa` / `.aab` sizes; a native SDK bump shows up here.

## Web

- Lab: Lighthouse (`bunx lighthouse <url> --only-categories=performance --output=json`),
  or the browser MCP's vitals / Lighthouse / performance-trace tools. LCP, CLS, INP,
  TBT, JS transferred.
- Network: waterfall in the HAR; duplicate fetches, waterfalls that could be parallel,
  cache headers.
- Bundle: the bundler's analyzer (`vite build` + `rollup-plugin-visualizer`, `next build`
  output, `webpack-bundle-analyzer`).
- Field (after release): CrUX or your RUM tool's page load and AJAX timings.
- Budgets: Core Web Vitals "good" at the 75th percentile: LCP ≤ 2.5 s, INP ≤ 200 ms,
  CLS ≤ 0.1 (web.dev/articles/vitals). Lab runs have no real users, so INP needs a scripted
  interaction (or TBT as its lab stand-in); judge lab numbers against base, field numbers
  against the budget.
- Lab setup: the same throttling profile for base and change (Lighthouse's default mobile
  profile, or a fixed CPU / network throttle in a Playwright trace), a production build, a
  cold cache per run, at least 3 runs.
- Interactions that matter in editors and portals: open the editor, switch a tab, drag an item,
  type in a big form, save. Measure each with a performance trace (long tasks, INP of that
  interaction) on base and change.
- Memory: repeat the critical flow 10× in one tab, then a heap snapshot (CDP / DevTools);
  detached DOM nodes and growing listeners are the usual leaks in SPAs.

## API / backend

- Load: `oha`, `hey` or k6 against a non-prod environment, same concurrency for base and
  change; compare p50/p95/p99 and error rate.
- Queries: `EXPLAIN ANALYZE` the new/changed queries on production-like data volume;
  count queries per request in the logs (N+1 shows as a count that grows with the page).
- Jobs: duration and rows touched per run, before and after.
- Production: your APM's transaction p95 and throughput before vs after the deploy,
  same time window of the week.

## Recording

In the session file:

```
PERF  build base=<sha/version> change=<sha>  device=<…>  build type=release
metric                          base     change   delta   runs
cold start to home (s)          1.84     1.91     +4%     5
analytics requests at launch    9        13       +4      3
```

Evidence (traces, screenshots of Instruments/Perfetto, Lighthouse JSON) under
`evidence/perf/`. A delta beyond the run-to-run spread, a new duplicate request or
growing memory is a bug with these numbers as its evidence.

## App scope: soak, memory, test types

From Molyneaux: baseline (one user, the reference numbers), load, stress (past the limit, see how it fails), soak (hours at a normal rate: leaks, growth), spike. On a phone the soak is the one that matters: 30–60 min of an e2e loop over the Money flow plus seeded monkey bursts, memory sampled every 15–60 s (`dumpsys meminfo` TOTAL PSS, or your device tool's memory sampler), frames per minute (`dumpsys gfxinfo`), crash buffer read after each burst. Memory that climbs and holds is a working set; memory that keeps climbing and does not drop after leaving the screen is a leak.

USE per resource (Gregg): JS thread (CDP CPU profile, long tasks), UI thread (frames, hitches), memory (PSS / footprint), network (requests per flow, idle traffic), storage (MMKV / cache size over a soak).

## Motion standards (Emil Kowalski)

Source: github.com/emilkowalski/skills, checked 2026-11-09 at commit `715c1807`. For React Native
the build rules come from `skills/animate-expo/` (`SKILL.md`, `RECIPES.md`); drag, swipe, sheet and
hold rules from `skills/gestures/`; several elements moving together from `skills/choreograph/`
(both are written for web with Motion / Vaul / CSS: the rules below are their RN translation); the review method and
report format from `skills/review-animations/` (`SKILL.md`, `STANDARDS.md`, which is web-oriented:
use its principles, not its CSS numbers). Cite these values in findings; don't approximate. Where
the two disagree, animate-expo wins on mobile.

### Should it animate (frequency gate)

| How often the user sees it | Decision |
|---|---|
| 100+ times a day: tab switches, keyboard, scrolling, settings toggles | No animation; platform default or nothing. Tabs never slide (`animation: 'none'`) |
| Tens of times a day: press feedback, list navigation, row selection | Near-imperceptible only: under 150 ms, or nothing |
| Occasional: sheets, modals, toasts, onboarding steps | Standard animation |
| Rare / first time: success, empty states, celebration | The delight budget lives here |

Every animation names one purpose: feedback, spatial consistency, state indication, preventing a
jarring change, explanation, or delight (rare tier only). "Can't name it? Don't build it." Lists
the user scrolls past all day should already be there: entrances are for content they wait on.

### Duration (mobile)

| Element | Duration |
|---|---|
| Press feedback | 100–150 ms (recipe: 120 ms, scale 0.97) |
| Toggle, chip, small state change | 150–200 ms |
| Sheet, modal, drawer | spring, ~300 ms perceived |
| Screen transition | the platform default, never overridden (iOS push ≈ 350 ms) |
| Toast | enter 300 ms ease-out, exit 250 ms |
| List reflow | `LinearTransition.duration(200)` as `itemLayoutAnimation` |
| Stagger | 30–80 ms per item, never blocks interaction |

Mobile UI animations stay under 300 ms. Exit about 20% faster than enter ("slow where the user
is deciding, fast where the system responds").

### Easing and springs

- Curves: `EASE_OUT = Easing.bezier(0.23, 1, 0.32, 1)` (enter / exit, the default),
  `EASE_IN_OUT = Easing.bezier(0.77, 0, 0.175, 1)` (moving or morphing on screen),
  `EASE_SHEET = Easing.bezier(0.32, 0.72, 0, 1)` (iOS sheet), `linear` only for constant motion.
  Never `ease-in` / `Easing.in(...)` on UI.
- If a finger was involved, use a spring: springs carry velocity through an interruption, timing
  curves restart. Reanimated configs: default settle `{ duration: 400, dampingRatio: 1 }`; snap
  back after drag `{ duration: 400, dampingRatio: 0.8, velocity }`; sheet / drawer
  `{ duration: 300, dampingRatio: 0.8, velocity }`; add `overshootClamping: true` where it must not
  pass an edge. Bounce only when the gesture carried momentum.
- Never `scale(0)`: start from 0.9–0.97 with opacity 0. Keep translate first in the transform array.

### React Native rules (animate-expo)

- Reanimated, never core `Animated`; `Gesture.Pan()`, never `PanResponder`.
- Only `transform` and `opacity` are free; `width`, `height`, `margin`, `padding`, `flex`, `top`,
  `left`, `gap` run Yoga layout every frame (exception: an absolutely positioned childless element
  such as a tab pill or progress fill). No animated Android `elevation` (fade a pre-shadowed layer),
  no animated `BlurView` intensity (crossfade a static one).
- Threading: never `setState` from a gesture or scroll handler; `scheduleOnRN` (react-native-worklets),
  not `runOnJS`, and not inside `onUpdate` (use `onEnd` or `useAnimatedReaction` at a threshold);
  shared values via `.get()` / `.set()`, never read during render.
- Tool per job: press / toggle → Reanimated CSS transition; mount / unmount → layout animations
  (`entering`, `exiting`), never `entering` on virtualised list rows; finger or scroll →
  `useSharedValue` + `Gesture` + `useAnimatedStyle`; screens → native stack options (with a custom
  `animation`, set `animationMatchesGesture: true`); sheets → `presentation: 'formSheet'`; keyboard →
  `react-native-keyboard-controller`, never `Keyboard.addListener` + timing.
- Collapsing header: never animate `height`; translate inside a fixed container, `Extrapolation.CLAMP`.
- formSheet: Android caps detents at three, `sheetGrabberVisible` is iOS-only, Android form sheets
  can't host native headers or nested stacks, `fitToContents` needs sized content.

### Gestures and interruption

- Everything a user can trigger rapidly must be interruptible: transitions and springs retarget from
  the current value; keyframes restart from zero. Grabbing mid-animation continues from where the eye
  last saw it (`onStart` captures the current value).
- Sheets dismiss on velocity **or** distance ("a flick is enough"): project the release
  (`decelerationRate = 0.998`) and dismiss past 40% of the height.
- Axis lock: `activeOffsetY([-10, 10])` for sheets, `activeOffsetX([-10, 10])` for swipe, or the pan
  steals scroll. Rubber-band at boundaries (`constant = 0.55`), never a hard stop.
- Press: feedback on press-in, commit on press-out; targets ≥ 44×44 pt / 48 dp via `hitSlop`.

From `gestures`: every gesture has two phases, and mixing them up is the main reason a gesture
feels wrong.

| Phase | Rule | Oracle (what goes red) |
|---|---|---|
| Track (finger down) | Position maps 1:1 to the finger: `onUpdate` sets `start + event.translationY` directly. No `withSpring` / `withTiming` while the finger is down | In a frame-stepped recording the element trails the finger, or `withSpring`/`withTiming` appears in `onUpdate` |
| Track | No React state per move event; no animated parent style that every child recomputes (drive the dragged element's own `transform`) | `setState` / `scheduleOnRN` in `onUpdate`; frames drop as the list under the sheet grows |
| Track | Past a boundary: rubber-band resistance, never a hard stop | Drag past the edge: the element stops dead |
| Release | `withSpring` seeded with `event.velocityY`, never a fixed-duration timing | Two flicks of different speed land with identical timing |
| Release | Dismiss on distance **or** velocity; under the threshold, snap back fast | A short fast flick doesn't dismiss; a slow snap-back (> ~300 ms) |
| Release | Bounce only after a drag; the same element closed by a button has none (`dampingRatio: 1`) | Button-close overshoots |
| Anything a gesture can touch | Springs or transitions only, never keyframes (`withSequence`, CSS `@keyframes`, Lottie): they restart from zero | Grab mid-animation: the element jumps |
| Linked values | Overlay opacity, background scale, etc. are `interpolate` of the dragged shared value, not separate animations | Drag halfway and reverse: overlay and sheet drift apart |
| Direction | An element dismisses along the axis it entered on (a toast from the bottom swipes down) | Dismiss axis differs from the entry axis |
| Hold to confirm | `linear` during the hold (it shows time passing); released early, snap back fast with ease-out | Eased hold progress, or a cancel as slow as the hold |
| Reduced motion | Tracking stays (the user makes that motion); momentum fling, bounce and decoration go | Reduce motion on: tracking disabled, or bounce still there |

Library first: a sheet or drawer uses the native `formSheet` or the app's existing sheet component;
a hand-rolled one is a finding unless no library covers the interaction. A spring that feels odd
usually needs more damping; a gesture that stutters is a performance bug (track-phase rules first).

### Several elements together (choreography)

From `choreograph`: good choreography cuts moving parts and runs the rest in parallel; sequence only
when the order means something (reading order, cause then effect, one thing arriving before another).

- One entrance per container: a sheet that slides in does not also stagger its rows.
- No stagger on high-frequency UI (tab content, menus, list rows opened all day, search results).
- No uniform stagger (same delay, distance, duration for every item): vary by role. Lead moves
  first and furthest, support less, decoration only fades. 30–80 ms steps, total under ~300 ms,
  stagger only the first handful.
- Choreography never blocks input: anything visible is tappable; a late item never holds a button back.
- A leaving element frees its space at once, so siblings close the gap while it fades
  (`exiting` + `LinearTransition` on the siblings), not after the exit ends. Swapping views in one
  container is a crossfade.
- Sub-animations of one component share one duration and easing family.
- Exits all go at once, shorter, no reverse stagger, toward the side they entered from. Forward
  moves content left, back moves it right.
- A resize between views scales its duration by the distance (clamped), so a small jump doesn't flicker.
- Interruption: re-trigger mid-sequence (Next twice fast, close while opening): in-flight animations
  stop before new ones start, never stack, never leave two views mounted.

### Accessibility, haptics, 120 Hz

- Reduced motion ships with the animation: "fewer and gentler, not zero". Keep opacity and colour,
  drop translation, scale, parallax and overshoot; screen transitions become `fade`
  (`useReducedMotion()`, `ReduceMotion.System`).
- Text scaling: never animate to a hard-coded height; measure with `onLayout` or animate a transform.
- Haptics: `selectionAsync` for a value ticking past a step; `impactAsync(Light)` for a snap home,
  a detent catching, a drag committing; `Medium` for a heavy landing or destructive action;
  `notificationAsync(Success | Error)` for results. Same frame as the visual, one per user action,
  never on scroll or per frame, never the only feedback.
- 120 Hz: `CADisableMinimumFrameDurationOnPhone` must be in Info.plist (Expo sets it by default:
  confirm it); frame budget 8 ms, not 16.
- Feel is judged on a release build on the slowest supported device, never Expo Go or a simulator.

### Checking it

Record the transition (your device tool, or `xcrun simctl io booted recordVideo`; on device a
screen recording), step through frames, measure start to settle, and compare with the tables. Read dropped
frames across the transition (`dumpsys gfxinfo`, Instruments Animation Hitches). Repeat with reduce motion on,
with the largest text size, and by interrupting each animation mid-way (tap again, grab the sheet).
For each gesture, drive it on a real device and record it: a slow drag (does the element stay
under the finger frame by frame?), a short fast flick and a long slow drag under the threshold
(dismiss vs snap back), a drag past the edge (rubber-band), a drag reversed halfway (linked values
stay in step), and a grab during the release spring (no jump).
Also read the code of each animation in scope against the RN rules above (`file:line`).

### Reporting (review-animations format)

1. A findings table, one row per issue: `Before | After | Why`, with `file:line` and the exact
   value from these standards.
2. A verdict grouped by impact tier, highest first, empty tiers left out: feel-breaking
   regressions · missed simplifications · performance · interruptibility and timing · origin,
   physicality and cohesion · accessibility.
3. A decision: **Block** or **Approve** (approval is earned, not assumed).

Prefer fixes in this order: delete, reduce, fix easing, fix origin / physicality, make
interruptible, move to transform / opacity, asymmetric timing, polish, accessibility and cohesion.
A dropped frame in a transition is also a performance bug (`B#`).
