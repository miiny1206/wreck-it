# Attacks: variations, tours and crash attacks

Pick the rows that apply to each variable in the model, not all of them. Part 1 is variation heuristics for any target; part 2 is tours; part 3 is crash and stuck-state attacks for a React Native app; part 4 is the oracles that need no spec.

## Data

| Heuristic | Try |
|---|---|
| Zero / one / many | empty list, 1 item, 100+ items |
| None / some / all | no option selected, a few, every one |
| Beginning / middle / end | first item, a middle one, last one; first/last page |
| Boundaries | exactly at the threshold, ±1, ±0.01 |
| Too small / just right / too big | empty string, whitespace only, very long text, huge number |
| Goldilocks | values that are valid but unusual (max qty, long names, 0.00 price) |
| Special characters | emoji, accents, RTL (Arabic), `<b>`/`'`/`"`/`&`, newline |
| Numbers | 0, negative, decimals, currency rounding, different decimal separators |
| Dates & time | today, midnight, end of month, leap day, other timezone, DST switch |
| Missing / null | field absent, null, wrong type, extra unexpected field |
| Stale | data that changed or was deleted elsewhere since we loaded it |
| Follow the data | enter a value, then find every place it shows up or is sent; check all of them |

## Sequence & interaction

| Heuristic | Try |
|---|---|
| Reorder | do the steps in a different order |
| Skip | skip an "obviously required" step |
| Repeat | do it twice, then ten times |
| Undo / back | undo, back button, cancel halfway |
| Interrupt | leave mid-flow (background, close tab, lose network), come back |
| Abandon & resume | start, abandon, resume much later |
| Fast | double tap/click, rapid repeated actions |
| During loading | act while something is still loading |
| Concurrent | same action from two places (two tabs, two devices, app + web) |

## Timing

- Before / during / after an async operation.
- After a timeout or expiry (token, session, cart, cache TTL, discount end date).
- Slow dependency: what does the user see for 10 s? Does a late response overwrite
  newer state?

## Count, especially for events and side effects

Every side effect (analytics event, e-mail, push, charge, API write) must happen
**exactly once**. Test for 0 and 2, not just "it showed up".

## Entities (CRUD)

For each noun: create, read, update, delete, in each context (guest/logged in,
offline/online, from another device, from the admin side). Then "deleted or unpublished
elsewhere while this screen still holds it".

## Context

Config/feature flag on and off · locale and currency · user role/permission ·
platform and version · environment (dev/staging/prod keys) · brand/tenant ·
upgrade from old version with existing data vs fresh install.

## Never / Always prompts

Ask these to find invariants:
- What must never be lost? (cart, input, login, order)
- What must never happen twice? (charge, event, e-mail, coupon)
- What must never be shown to the wrong person? (other user's data, wrong price/currency)
- What must always be true after any action? (counts match the list, totals add up,
  UI matches the source of truth)
- What must always fail loudly rather than silently?

## Blast radius

The diff touched a shared component/hook/service/link/middleware → list every consumer
and give them a regression charter. "I only changed screen A" is rarely true.

## Tours (Whittaker, *Exploratory Software Testing*)

| Tour | Do |
|---|---|
| Money | the features customers pay for: search → PLP → PDP → cart → checkout |
| Landmark | hop between key features in different orders |
| Back Alley | the least used features (settings, legal pages, order history, delete account) |
| Obsessive-Compulsive | repeat one action many times (add, remove, add; open, close) |
| All-Nighter | never close the app: soak |
| Saboteur | take resources away: permissions, network, memory, storage |
| Rained-Out | cancel mid-operation: back, kill, background during a request |
| FedEx | follow one piece of data through every screen and every request it reaches |

## Crash and stuck-state attacks (React Native)

Each row is a variation for a charter. Source in brackets: [W-B] Whittaker, *How to Break
Software*; [W-T] Whittaker, *Exploratory Software Testing* tours; [N] Nygard, *Release It!*;
[C] chaos engineering; [P] platform docs. Commands assume Android emulator `<pkg>`; iOS
equivalents where they exist.

### Launch and permissions

| Attack | How | Watch for |
|---|---|---|
| Fresh install, answer every OS prompt each way [W-T Saboteur] | e2e `app.clearState()`, then Allow / Don't allow / Don't allow twice (Android 13+ makes the second deny permanent) | stuck splash, prompt loop, crash after deny |
| Permission revoked while backgrounded [P] | e2e `device.setPermission('notifications','deny')` or Settings, then resume | crash on resume, stale UI |
| Launch offline [N integration points] | e2e `device.setAirplaneMode(true)` before `app.open()` | infinite spinner, crash, no retry when back online |
| Launch with a slow backend [N slow responses] | proxy throttle or a breakpoint on the settings call | splash forever, watchdog kill on iOS (~20 s) |
| Open from a malformed deep link / push payload [W-B input] | `device.openLink('<scheme>://product/%%%')`, `xcrun simctl push` with missing fields | crash in routing, blank screen |

### Data (worst-case catalogue) [W-B data attacks; break-ui]

Product with no images, one variant, 100+ variants, every variant sold out, price 0.00, compare-at
lower than price, very long title and description with HTML, missing brand metafields (colour
group, size guide), collection with 0 products and with 1,000+, search returning nothing and
returning everything, cart with 50 lines, quantity at the store's max, emoji and RTL text in
customer names and addresses. Find real ones in the store first (Admin search); a staging product
built for the test is second best.

### Lifecycle [P; W-T Saboteur, Obsessive-Compulsive]

| Attack | Android | iOS |
|---|---|---|
| Background → resume, 10× fast | `adb shell input keyevent HOME`, reopen | `xcrun simctl launch` / home gesture |
| Process death and restore | HOME, `adb shell am kill <pkg>`, reopen from recents | no direct equivalent; jetsam on device under memory pressure |
| Don't keep activities | `adb shell settings put global always_finish_activities 1` (reset to 0) | n/a |
| Memory pressure | `adb shell am send-trim-memory <pkg> RUNNING_CRITICAL` (also MODERATE, COMPLETE) | Simulator menu: Simulate Memory Warning |
| Rotation, split screen | e2e `device.setOrientation`, `adb shell wm size` | `device.setOrientation` |
| Dark mode, largest text | e2e `device.setAppearance('dark')`, the device tool's largest accessibility text size | same |
| Interrupt mid-operation (back during checkout, kill during add-to-cart) [W-T Rained-Out] | e2e `back`, `closeApp` mid-request | same |

### Network and integrations [N; C]

For each integration: timeout, 5xx, 429, malformed JSON, empty body, very slow (10 s), offline →
online mid-flow, duplicate response. Use the proxy's map local, block, throttle and replay. Hypothesis per experiment (chaos): "the rest of the app stays
usable and the failing part says so". Watch for: one integration's failure taking down the screen
(missing bulkhead), retries without backoff (dogpile / self-denial), a list with no page size
(unbounded result set).

### Endurance [W-T All-Nighter; Molyneaux soak]

30–60 min: an e2e loop over the Money flow plus seeded monkey bursts
(`adb shell monkey -p <pkg> -s <seed> --throttle 300 --pct-syskeys 0 -v 2000`), memory sampled every
minute (`adb shell dumpsys meminfo <pkg>`, or your device tool's memory sampler), crash buffer read after each burst. Growth that
does not come back after leaving the screen is a leak; record the seed of any crash.

## Implicit oracles (no expected value needed)

A crash, an ANR, a hang over 500 ms, a red box, a stuck landmark, a request or prompt repeating
with no user action, memory that only grows. These need no spec, which is why random and
endurance runs can find bugs nobody wrote a test for.

- **Web**: an uncaught `pageerror`, an unhandled rejection, a `console.error` not on the
  allowlist, a hydration warning, a 5xx or a failed request, a spinner past its timeout, the
  same request twice without a user action, a blank page from one failing widget (`web.md`).
- **API**: a 5xx, a stack in a body or an unhandled exception in the log, a timeout, a job that
  never finishes, a response that breaks its own schema (`api-backend.md`).
- **Any test**: a test that passes 9 times in 10 (`hunt.md` step 6b).
