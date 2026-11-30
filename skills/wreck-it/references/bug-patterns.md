# Bug patterns (learned)

Each entry is a shape of bug that really happened. When modelling a change, ask whether each pattern could
apply; if so, add its "Catch with" variation or invariant to the plan. Append new entries at the bottom after
each debrief (step 10 of SKILL.md). Entries marked "test side" are bugs in the harness, not the product.

Format:

```
## <n>. <general shape>
Instance: <what happened, anonymised>
Catch with: <variation, state pair or invariant + oracle>
```

---

## 1. Lifecycle event fires twice, or only on one kind of launch
Instance: an "Opened App" analytics event fired twice per open (cold start plus AppState `active`). The
"became active" handler ran only on cold start, never on resume.
Catch with: state matrix cold start × warm resume × open from push × open from deep link; invariant "exactly
one event per open"; oracle = the external dashboard's timeline.

## 2. Two sources of truth drift apart
Instance: a wishlist badge counted items from one REST service (which keeps unpublished products) while the list
rendered from the storefront API.
Catch with: invariant "count shown == items listed"; variation "entity unpublished or deleted on the backend while
still referenced".

## 3. An external system silently rejects a wrong key or identity
Instance: an app-only coupon needs a specific cart attribute; the wrong key means no discount and no error. A
marketing SDK resolves its in-app form whitelist by email, so a profile without email is refused without a word.
Catch with: check the effect on the external side (discount applied in the commerce backend, form shown for that
profile), never only "the request returned 200"; variation identity with and without email, guest vs signed in.

## 4. Clean merge, broken semantics
Instance: a cherry-pick merged cleanly but left two `attributes` keys in one object literal; the second silently
overwrote the first.
Catch with: after a merge or cherry-pick that touches the same object or function, rerun the charters of both
changes, not only the new one.

## 5. Environment leftovers from another branch
Instance: a patch-package patch from another branch stayed in `node_modules`: short cards, overflowing swatches,
the wrong font.
Catch with: reinstall dependencies before testing a branch (or check patched packages match it). "Looks wrong only
on my machine" means suspect the environment first.

## 6. A static list misses new values
Instance: colour swatch images came from a hard-coded identifier list; new colours rendered as white squares.
Catch with: data variation "a value added after the code was written" (new colour, locale, page type, enum member).

## 7. One platform silently depends on another platform's assets or config
Instance: the Android splash read the iOS image set, so an Android build still needed the iOS assets.
Catch with: build and test each platform from a clean checkout with only its own inputs.

## 8. Re-initialisation doubles registrations
Instance: an analytics destination was added from a component; every repeated `init()` doubled every event.
Catch with: variation "init or mount runs twice" (remount, re-login, re-init on network recovery); invariant "each
event exactly once".

## 9. Declared done on unit tests; the real request was wrong
Instance: hundreds of green unit tests and a commit proposed before any device run. The tests mocked the SDK, so
they could not see that its new version builds a variant id from a third `platform` argument. Without it the real
request carried `$undefined:::...` and the vendor dropped it silently.
Catch with: the evidence rule (only real runs tick items), the request body read on the proxy, and the vendor's own
response or profile. Mutation: remove the argument and confirm the captured id shows `$undefined`.

## 10. A release gate built from past incidents is blind where nothing has gone wrong yet
Instance: a package release gate had one rule per past incident. The first mutation run found 6 faults it passed,
none of which had happened before, so no rule existed for them.
Catch with: a scope invariant next to the incident rules ("everything the package ships equals the reviewed source
byte for byte, and nothing else ships"), plus random bit flips over every payload, which must all go red.

## 11. A mutation goes red for a different reason than the one it claims
Instance: a mutation named "op for an unregistered archive" was red, but on two other rules. The rebuild
re-registered the archive, so the claimed fault never existed and its rule was never exercised.
Catch with: each mutation names the rule it must trip; the harness reports MISS when red comes only from other
rules. Then fix the mutation or the rule, not the expectation.

## 12. A scratch-file cache keyed by name collides across copies and fills the disk
Instance: a tool cached decrypted files by name and size. Parallel mutation workers renamed each other's temp
files, and 18 GB of scratch files piled up in TMPDIR.
Catch with: variation "the same tool run in parallel on copies of one file"; key on inode and mtime, per-process
temp names, no cache for throwaway copies; watch free disk during generative runs.

## 13. A port ships the catalogue but only a sample of the assets behind it
Instance: a port sold 279 items but shipped models for 5 of them. Every test used a starter item and stayed green;
the first item a new user is rewarded with was invisible.
Catch with: a census of "every row the data offers × the asset it needs", with a positive control, before any run;
variation "an item the user gets later" (bought, rewarded), not only the starter kit.

## 14. Client and server each keep a copy of a counter and only one is wrong
Instance: the server held a full clip at spawn, the client believed it was empty and forced a reload. From the
user's seat it looked like a server bug.
Catch with: drive the server with a headless peer that does not do what the client does and read the server's own
counter; the disagreement points at the wrong side.

## 15. Retry on "back online" also fires when the network never went away
Instance: in a boot error state, the offline screen's effect called RETRY whenever the device was online, including
on mount. Online plus a 503 from the settings call gave error, retry, boot, error: 340 boots a minute, a spinner
forever, "Try again" never shown. Offline at launch did not loop, so the obvious offline test was green.
Catch with: fault matrix cell "a dependency fails while the network is up" on every boot call; invariant "no
request repeats without a user action", counted on the proxy over 60 s; a boot simulation with bounded retries.

## 16. "Wait a frame" between dismiss and present breaks on a newer OS
Instance: guest checkout dismissed a sign-in sheet, then presented the checkout sheet after two animation frames.
On the newest iOS, 3 of 5 tries logged "Attempt to present … whose view is not in the window hierarchy" and
nothing opened. Android was fine.
Catch with: repeat every dismiss → present transition 5× per platform on the newest OS; oracle = the presented
screen's landmark plus that UIKit log line. Prefer a dismissal completion callback to frame counts.

## 17. Transport error text reaches the user
Instance: a dozen hooks passed the GraphQL client's `error.message` to the error toast, so a 500 or 429 showed
"Response not successful: Received status code 500", in English, whatever the app language.
Catch with: invariant "never raw technical text on screen" in every fault cell (status codes, "Error", stack-like
text); variation: app language other than English.

## 18. A default selection the user never made
Instance: the product page preselected the first size with the picker below the fold, so Add to cart on the first
screen added a size nobody chose. The website selects none.
Catch with: compare every preselected option with the web store; variation "act on the first screen without
scrolling"; invariant "every option sent to the cart was chosen or is the only one".

## 19. Layout holds at "large" text but not at the largest accessibility size
Instance: at iOS's largest accessibility size the cart's Checkout button covered the total and delete, and the
sign-in sheet showed only clipped text, so checkout was impossible. The largest non-accessibility size and Android
at font scale 2.0 were fine.
Catch with: screenshot baselines of the money flow at each platform's largest size; oracle = every action of the
flow still reachable by locator.

## 20. Retries and a single worker hide flaky tests (test side)
Instance: a Playwright config ran with `retries: 2` and `workers: 1` against a shared backend, so a test that failed
1 run in 3 reported green.
Catch with: the stability pass (`--repeat-each=10 --retries=0 --fail-on-flaky-tests` at CI's worker count); read
the config for `retries`, `workers: 1` and `describe.serial` during research. Keep a mutation's call counter in a
file: Playwright gives a failed test a new worker, so an in-module counter restarts.

## 21. A suite that is red by design blocks every tool that needs a green start (test side)
Instance: 62 tests reproduced open bugs and simply failed, with no expected-failure marker. CI could never pass, and
the mutation tool refused to run until each repro was excluded by name.
Catch with: run the default test command once on the base branch during research; if it is red, list what is red on
purpose and propose a marker (`it.fails`, a `bugs` project, a known-failures file).

## 22. Parallel workspaces oversubscribe the CPU and short timeouts look flaky (test side)
Instance: a monorepo ran 4 apps' unit tests at once; 71 tests failed intermittently on 5 s timeouts and almost all
passed with concurrency 1.
Catch with: run the stability pass both alone and in the full parallel run; a test that fails only in the full run
is load, not order. Fix the scheduling, not the timeout.

## 23. Date presets computed from "now" break on a period boundary
Instance: "This year" = [1 Jan, yesterday], so on 1 January the range ran backwards and the picker swapped the ends.
Later, on a Sunday, "Last week" and "Last 7 days" covered the same days and the picker highlighted the wrong one.
Catch with: a property over every date ("start <= end, end <= today, span matches the label") with examples on 1
January, month ends, leap days and each weekday; confirm on the real build with a faked clock.

## 24. A feature tested only on fixtures because the real environment lacks its backend
Instance: every request of a feature was answered by a route in the e2e suite; on the test environment the API was
404, the screen showed an empty list, and a story asserted that silence.
Catch with: for every endpoint a suite answers itself, one real GET on the test environment during research. A 404
there means the charter cannot be verified (`[-]`), not that it passed.

## 25. Two fixtures for one endpoint disagree, and the code trusts one of them (test side)
Instance: integration tests answered every write with `{data: {}}`, the e2e answered one create with `data: 77`. The
screen took `data` as the new id, so the integration run requested `.../[object Object]`.
Catch with: dump what the mocks answer and diff key paths and types per endpoint against the real response and
against each other. Mutation: rename a fixture key, the diff must list it.

## 26. A form takes input before its data loads, then the load overwrites it
Instance: colour inputs showed defaults and were editable until the saved layout arrived, which then replaced what
was typed, 5 of 5 times, with no message.
Catch with: delay the load, type at once, wait; invariant "typed input is kept or the field is not editable yet".

## 27. A long run on a laptop dies with the host (test side)
Instance: the laptop slept 10 minutes into a long e2e run; the browser socket hung and every remaining test waited
30 s to connect: 427 reds over 6 hours.
Catch with: run long passes under `caffeinate -i` with `--max-failures`; check the sleep log before believing a
cascade; make the fixture fail fast once the browser is gone.

## 28. A hand-written cloud client never retries
Instance: a hand-written signed client called the database once per request, so one 500, reset or throttle failed
the whole request, where the official SDK retries.
Catch with: a fault proxy that fails one call per operation (`times: 1`); the request must still succeed.

## 29. A lock retry finds its own lock and waits out the lease
Instance: the conditional write that took a lock reached the database, but the answer was lost; the retry failed
its own condition and every caller waited 40 s.
Catch with: a "lost" fault (the upstream acts, the caller never hears back). Fix: the condition also accepts its
own owner.

## 30. A cleanup failure overrides a committed result
Instance: the lock release in `finally` threw after the save had written its row, so the user saw an error for a
save that worked.
Catch with: fail only the release; the call must still answer ok, and the next caller must not fail.

## 31. A config refresh takes the site down
Instance: a config reload every TTL threw when the config store was down or one value was bad, so a config-store
blip became a full outage although the running config was fine.
Catch with: a config-store 500 or a bad edit after the TTL; the service must keep serving the last good config and
log an error.

## 32. Scenario tests split into steps fail under random order (test side)
Instance: "flow" tests shared `let` state between steps; green in file order, red with randomised order.
Catch with: the stability pass with shuffled order; move shared setup into `beforeAll`.

## 33. A system setting changed mid-flow recreates the Android activity
Instance: changing the font size while on the cart dropped the user on Home. The activity's `configChanges` lacked
`fontScale`, so Android recreated it and the React tree remounted at the start route. iOS applied the change live.
Catch with: variation "change a system setting deep in a flow" (font scale, display size, locale, dark mode) on
Android; oracle = the same screen and state after the change. Read `configChanges` from the release APK
(`aapt2 dump xmltree`).

## 34. A debug flag left on in the release build
Instance: an i18n library's `debug: true` printed every language's resources to the device log at each launch,
formatted on the JS thread during boot. The release engine does not strip console calls.
Catch with: read the device log of a release launch to Home and expect only warnings and errors; grep for
`debug: true`, `__DEV__ ||` and verbose SDK log levels.

## 35. Internal and debug routes reachable by deep link in a store build
Instance: every file route was linkable by the app scheme. A support screen (device key, push token, reset app)
opened for anyone, and an address form opened without its params crashed into the error boundary.
Catch with: list every route file and open each by scheme as a guest; oracle = a sign-in prompt or a safe screen,
never team tooling, customer data or the error boundary.

## 36. The end of a list sits under a floating tab bar
Instance: the last rows of the account screen (Log out, Stores) sat under the floating tab bar and could not be
scrolled clear: 21 of 56 pt tappable.
Catch with: scroll every list to its end and compare the last row's bounds with the tab bar's; an accessibility
sweep flags named buttons under 24 pt.

## 37. A tap during a list swap is lost (test side)
Instance: after Enter, search suggestions (same test id as the results) stayed visible for ~100 ms; the test tapped
one as the results replaced it, 6 of 33 soak rounds red.
Catch with: wait for a landmark only the destination has before tapping a locator both screens share; when a soak
fails at one step, compare the tapped node with the failure screenshot.

## 38. A property's generator yields values the format cannot carry (test side)
Instance: `fc.jsonValue()` yields `-0`, which JSON writes as `0`, so a round-trip property failed on fresh seeds while
the parser was right. Fixed seeds had hidden it for a week.
Catch with: rerun properties on fresh seeds each session; map generated values through the format first when the
property is about the parser.

## 39. Icon-only buttons with no accessible name
Instance: the cart line's wishlist and delete icons read as "button" on both platforms; the product page had 9 such
buttons and the home banner exposed nothing.
Catch with: an accessibility sweep over the money flow listing role button with no name (and images with baked-in
text); one repro per screen naming the test ids.

## 40. A sign-out test ends the real shared session after its guard is gone (test side)
Instance: sign-out tests faked the IdP's end-session call, but the product sends it only after an async discovery
call. The tests returned on reaching `/logout`, the next test's `unrouteAll()` dropped the fake route, and the late
request ended the real SSO session for every app in that browser. Mid-run every call went 401, and a write-then-
restore script lost its restore.
Catch with: a test that fakes a side effect to protect shared state awaits that exact request
(`waitForRequest`) before it returns; count requests to the real endpoint across the unroute boundary; every write
script verifies its restore and keeps the backup.

## 41. A preview server serves a stale bundle after a rebuild (test side)
Instance: a preview server kept the old manifest in memory; after a rebuild into the same directory the shell
pointed at deleted chunks (or every new asset answered 500), the page was blank, and a mutation run read as "fixed".
Catch with: restart the preview after every build; before a suite, fetch `/` and one asset from the built
`index.html` and expect 200; a mutation run counts only when its canary is visible.

## 42. Compiled React code runs outside a render on a production build
Instance: with React Compiler on and one React copy, most e2e reds on the prod build were
`Cannot read properties of null (reading 'useMemoCache')`, only on warm pages and never with a debugger attached.
Catch with: run the e2e suite on the release build, not only the dev server; group reds by error-screen text. A null
dispatcher with one React copy means a compiled hook called as a plain function, not a duplicate React.

## 43. A screen recorder left running when the recorded action throws (test side)
Instance: a helper stopped `adb shell screenrecord` only after the action returned; a failed launch left recorders
encoding for minutes, the emulator starved, and later tests failed in their launch helpers.
Catch with: stop every recorder, proxy rule and device setting in `finally`; after a stability pass count stray
processes on the device and treat any as a harness bug.

## 44. A system ANR dialog outlives its stall and covers every later test (test side)
Instance: a "System UI isn't responding" dialog raised while the host was overloaded sat over the app for two hours;
four runs failed before their oracles, two read as app bugs until someone opened the screenshot.
Catch with: before each Android pass, log and close leftover dialogs (`dumpsys window`,
`am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS`) and wait for an idle emulator; look at the failure
screenshot before calling a one-off failure a flake or a bug.

## 45. A mutation the live backend absorbs (test side)
Instance: a planned mutation (a nonsense search term must give no results) stayed green because the backend's search
returned the whole catalogue for it. The oracle was fine; the mutation broke nothing.
Catch with: when a mutation stays green, read the wire before calling the oracle blind; break the dependency at the
boundary instead (a proxy fault), which no backend setting can absorb.

## 46. The crash oracle reads the buffer before the native dump lands (test side)
Instance: after `kill -SEGV`, the tombstone reached `logcat -b crash` about 7 s later; a check at 6 s read an empty
buffer. `am crash` on a recent API level only killed the release app.
Catch with: prove the crash oracle with a real signal and wait for "has died" before reading; let a test settle a
few seconds before its final crash read.

## 47. One sibling endpoint skips the authz check the rest of the resource enforces
Instance: `/builder/<key>`, `/pages` and `/layouts` returned 401 for an app the caller did not own, but
`/builder/settings/<key>` returned 200 with that app's name and flags (cross-tenant IDOR). Two other siblings also
answered 200 with empty bodies, which hid the real leak unless someone read the body.
Catch with: run the authz matrix against every path under a resource with a foreign key; assert on the body (a real
field of the foreign object), not only the status. Keep a known foreign id as the control.

## 48. A prerendered shell hydrates against a different signed-in tree
Instance: a SPA build prerendered a generic shell without the user's token. A hard load of an authed route hydrated
that shell against the signed-in tree: React hydration errors on every hard load, and on heavy pages intermittent
crashes behind the error boundary. Client-side navigation to the same route was clean, and dev hid it.
Catch with: on a prerendered or SSR build, hard-load each authed route and watch for hydration errors; compare hard
load with in-app navigation. Fix: render authed routes client-only, or prerender a shell matching the pre-auth
loading state.

## 49. A test presses a key before the dialog owns focus (test side)
Instance: a test pressed Escape as soon as a modal was visible. The UI library moves focus into the dialog only after
its open animation, so the key went to the button behind it and the modal stayed open.
Catch with: before a keyboard action on a modal, wait until `document.activeElement` is inside it. Prove it by
disabling keyboard handling on the modal: the test must go red.

## 50. A locator keyed on text the asserted state removes (test side)
Instance: a test found a panel by its title, then polled for the panel to slide out. Closing it also removed the
title, so the locator matched nothing and the poll timed out. The product was right.
Catch with: when asserting something is gone, assert count 0, or locate it by something that survives the change.
Prove it by removing the close call: the test must go red.

## 51. A promise "fired and forgotten" with `void` still rejects
Instance: a helper was a bare `void promise`. A 500 showed its toast through `onError`, then also escaped as an
uncaught rejection (APM noise, 4 e2e reds). Same family: unawaited form validation calls.
Catch with: a page-error oracle that counts unhandled rejections, plus a mocked 4xx/5xx on every mutation a screen
fires. Prefer a non-rejecting `mutate` to `mutateAsync` when callbacks handle the result.

## 52. A shared error toast added on top of screens that already show their own
Instance: a branch added one toast for every failed mutation, with an opt-out flag. Two screens still toasted in
`onError` without opting out, so one failure showed two messages.
Catch with: when a global handler lands, grep every `onError` that toasts and check it opts out; in e2e assert the
exact list of toasts, never `.first()`, which hides a duplicate.

## 53. Oracles go red after a rebase because main changed the behaviour (test side)
Instance: main made colour inputs required and some menus read-only; 23 rebased tests still asserted the old rules
and went red while the app did what main meant.
Catch with: after a rebase, list main's changes in the merged range, grep the suite for each changed behaviour and
rewrite those oracles before the full run. Mutation-check each rewrite.

## 54. Shared test data changes under the suite (test side)
Instance: someone switched the shared test app to another API mode; every vendor test timed out waiting for a
checkbox. It looked like a hang.
Catch with: a spec that depends on a setting of a shared test app sets it in its own fixture, or asserts it up front
with a clear message.

## 55. A dependency override across a major breaks the test environment (test side)
Instance: an override to silence an audit warning pulled a major version the DOM test environment could not use;
request mocks stopped seeing requests and 521 tests went red.
Catch with: override only within the same major; run the full unit suite before and after any override.

## 56. Small harness traps (test side)
- A `grep` over several env files picked the placeholder from `.env.example`. Read a key from the one file meant to
  hold it and check its length or prefix.
- One shared browser profile kept `localStorage` between tests. Each test clears the keys it depends on, or the
  fixture resets them in `afterEach`. A test that passes alone and fails in the suite points here first.
- A localhost run hit CORS on an endpoint that is same-origin on the real host. Log `requestfailed` and console
  errors before calling a red a product bug.
- A tool's JSON on stdout got mixed with a plugin's log. Write JSON to a file (`--outputFile`) and read that.

## 57. A screenshot from one viewer's machine taken as what the customer saw
Instance: times were formatted in the viewer's timezone but labelled with the schedule's timezone. Support in
another timezone saw the wrong time and the fix re-converted the picked time. The customer had set the right time
and the schedule ran on time. The fix was merged, then reverted. The stored UTC value fitted both stories; only the
creator's location told them apart.
Catch with: the claims table (step 1a): who saw it, on which machine and timezone. Check the creator in production
logs before testing the diff, and ask whether the diff changes anything for the customer's own setup.

## 58. An oracle that can't see the status the code under test drops
Instance: an interceptor rejected a 403 with `response.data` only, so the status was gone and "no retry on 401/403"
never fired. The fix's own check passed because it read app state, not the wire. QA reopened it.
Catch with: inject the status at the network layer (proxy map-local) and count requests on the wire. Mutation:
revert the no-retry line, and the count must go up.

## 59. The error code you expect is not the one the server sends
Instance: the auth service rejected an invalid refresh token with 400, not 401/403. The fix signed out only on
401/403, so the dead session stayed. The ticket's own log showed a 400.
Catch with: a status table built from the logs and HAR (step 1a), with an expected outcome per code.

## 60. A sibling entry point of the same action left on the old code
Instance: a time was shown in five places (a modal, a list card, a detail popup, a confirm dialog, a preview). The
fix touched some of them.
Catch with: the feature map (step 1a). Grep the field and the copy across every app; one row per place.

## 61. QA tests a build that doesn't contain the fix
Instance: QA tested a build that lacked the commit and reported the bug as still there.
Catch with: a Build row: version and build number mapped to the commit, checked before handing over to QA.

## 62. QA's expectation is a rule; the fix and the table cover only the listed cases
Instance: QA listed 3 messages shown inside a bottom sheet and expected "close the sheet, toast at the top". The fix
opted in those 3 call sites. The shared sheet still hosted every other toast (network errors, 500, 401, validation
errors, cart recovery). The case reviewer flagged it, the author logged "already on base", the verifier marked the
row "pre-existing", and QA reopened with exactly those cases. Two other tickets that week were parked the same way.
Catch with: write the rule, then grep every producer of the behaviour (every toast source, every entry point) and
give each a row. Inside the rule, Fail on head is Fail, whatever base does. Fix at the shared layer that owns the
behaviour (the sheet's toast host), not per call site.
