# Mobile (iOS / Android / React Native)

## Variables and states

| Area | Variations |
|---|---|
| Lifecycle | cold start · warm resume · background > a few minutes · killed by user · killed by OS · opened from push · opened from deep/universal link · opened from a widget/shortcut |
| Install | fresh install · upgrade over the previous store version with persisted data (redux-persist/MMKV/GraphQL cache shape changes) · reinstall |
| Auth | guest · signed in · session expired while the app was in background · sign-out mid-flow · switch account · sign-in from checkout |
| Permissions | not asked yet · denied · granted · granted later in Settings · revoked in Settings while the app is in background |
| Network | offline at launch · drop mid-request · slow · airplane mode back off (does the queued request resume?) |
| Interruptions | incoming call · notification banner tap · control/notification centre · keyboard open · rotation · split screen (Android) · system dialog |
| Device | small screen · tablet · largest text size · dark mode · RTL locale · notch · Android gesture vs 3-button nav · low-end Android |
| Platform | iOS vs Android: the same feature often has different code paths or SDK behaviour; check the diff for both, show what differs |
| Timing | double tap · tap during loading · fast back · pull-to-refresh during load · navigate away before a response returns |
| White-label | brand config and flags on and off · remote config empty or missing · other brands' screens when shared code changed |

## Drivers and oracles

- Device budget. Emulators and simulators eat RAM (an Android AVD takes about 9 GB with the app running). Before
  booting one or starting a native build, run `scripts/device-slot wait android|ios|build`: it blocks until the
  machine is under its limits (default 2 emulators, 2 simulators, 1 build, 30% RAM free; override in
  `~/.config/device-slot`). Shut your own devices down when done. Six AVDs plus builds on a 32 GB machine once
  ended in a kernel panic. Put this line in every verifier brief. Run device work on a machine nobody types on.
- TC rows: drive the device with your device tool (agent-device, Maestro, Appium, Detox) and show each row as
  `evidence.md` says: a grid, or a clip for an interaction. Write automated e2e tests only for the Repro row
  and the app smoke.
- Automated tests keep their evidence: the runner's trace (steps, screen at failure, screenshot) is the evidence
  file. Read the trace's screen dump rather than eyeballing screenshots.
- Keep the e2e harness for an app in one place and pin its tool versions the same on every machine that runs it.
  Pass devices through env (`ANDROID_DEVICE`, `IOS_DEVICE`) rather than editing the config per machine.
- A device tool's `screenshot` can return a stale frame. Capture evidence images with
  `xcrun simctl io booted screenshot <file>` (Android: `adb exec-out screencap -p > <file>`) and check the
  status-bar clock against the capture time. An image alone never decides a verdict; an assertion or the request
  on the proxy does.
- iOS logs: `xcrun simctl spawn booted log stream --predicate 'process == "<App>"'`.
- Android logs: `adb logcat` (filter by tag or `ReactNativeJS`).
- Push: `xcrun simctl push booted <bundle-id> payload.apns`; Android: send from the provider's console.
- Reset iOS permissions: `xcrun simctl privacy booted reset all <bundle-id>`.
- Revoke an Android permission: `adb shell pm revoke <package> android.permission.POST_NOTIFICATIONS`.
- Android network: `adb shell svc wifi disable` / `svc data disable`.
- Deep link: `xcrun simctl openurl booted <url>`; `adb shell am start -a android.intent.action.VIEW -d <url>`.
- Kill vs background: kill = swipe away, `xcrun simctl terminate`, `adb shell am force-stop`; background = home.
  They are different states; test both.

## The proxy: the request oracle

Most mobile integration bugs show only on the wire: a missing argument becomes `$undefined` in a payload, a wrong
key is dropped, a 4xx is swallowed. Watch the real request from the device for every integration charter, with an
intercepting proxy (mitmproxy, Proxyman, Charles, Rockxy).

Setup, once per machine and device:
1. Start the proxy and enable TLS decryption only for the hosts under test (plus analytics SDK hosts).
2. iOS simulator: it uses the Mac's system proxy. Trust the proxy's CA in the simulator with
   `xcrun simctl keychain booted add-root-cert <ca.pem>`.
3. Android emulator: `adb shell settings put global http_proxy <host-ip>:<port>` (clear with `:0`); the debug
   build must trust user CAs (`network_security_config`). Real device: Wi-Fi proxy, install and trust the CA.
4. Turn the system proxy off when done: it routes the whole machine.
5. Never read the proxy's data directory by hand: it holds the root CA's private key.

Per variation:
- Clear the session before the action, so what is left belongs to it.
- Filter by host, method or status, then read the headers and body. Check the exact payload keys, ids and status
  code, not only that a request went out.
- Count requests per action for exactly-once invariants.
- Analytics: decode SDK uploads (Firebase/GA4, Segment...) and compare with the tracking plan.
- Evidence: export a HAR under `evidence/`; redact auth headers before attaching it to a ticket.

Batched SDKs send events seconds after the action, in order, and a relaunch first flushes events queued by earlier
killed sessions. Never prove an absence with a fixed window: wait for the precondition, fire a known sentinel
event, and once the sentinel arrives everything queued before it has too.

Environment mutations (mutation pass): block a host (down), map a response locally (fake 429/500 or a malformed
body), throttle (slow), break on a request and edit it mid-flight, replay a flow (duplicate delivery). Delete the
rules afterwards.

## Release-specific risks

A mobile release cannot be rolled back quickly. Raise impact for anything that crashes at launch, breaks sign-in,
breaks checkout, or corrupts persisted state on upgrade. Always run one charter on an upgrade install with data
from the current store build.

## Which build is actually running

A mutant that survives proves nothing until you know the app ran it. After an upgrade or perf charter the device
often still has a Release build installed, which runs its embedded bundle and never asks Metro, so every source
mutant "survives". Before each mutation pass, check the installed app, not what Metro serves: iOS
`xcrun simctl get_app_container booted <bundle> app` (a Hermes `main.jsbundle` and no `RCTPackagerConnection` in
`strings` of the binary means Release); Android `dumpsys package <pkg> | grep -i debuggable` plus the Metro request
in its log. Reinstall the Debug build, then rerun the mutant.

## Crash and stuck oracles

- Android: `adb logcat -b crash -c` before a variation, `adb logcat -b crash -d` after. Fatal Java/Kotlin
  exceptions and native crash summaries land there; a release-build JS error is
  `com.facebook.react.common.JavascriptException`. ANRs: `adb shell dumpsys dropbox --print data_app_anr`.
- iOS simulator: new `~/Library/Logs/DiagnosticReports/*.ips` newer than the variation's start (later moved to
  `Retired/`). Device: `xcrun devicectl device info files --device <id> --domain-type systemCrashLogs`, then
  `xcrun devicectl device copy from ...`. Symbolicate before reading.
- Watchdog (`0x8badf00d`), jetsam (memory) and thermal kills don't show in Xcode's Crashes organizer; read the
  device logs.
- Stuck: an e2e landmark with a timeout is the oracle; count repeating requests on the proxy or repeating log
  lines over 60 s.
- Process death (Android): HOME, then `adb shell am kill <pkg>` (kills only background processes), reopen from
  recents. `am force-stop` is a user kill, a different state.
- Seeded monkey: `adb shell monkey -p <pkg> -s <seed> --throttle 300 --pct-syskeys 0 -v <count>`; same seed, same
  events. Record the seed and event count with any crash.
