# Build and shipping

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
files), and prove it before the first clip: `python3 $S/env_compare.py <env the local build used> cmd:<CI's env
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
