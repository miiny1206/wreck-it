# Evidence: grid or clip

`grid.py -h` and `film.py compose -h` have the commands and options.

**Cases.** `Repro`: the reported steps. `QA`: each test case QA wrote on the ticket. `Edge`: a risk the proof showed.
`Regression`: another caller of the shared code. `Smoke`: the journey in `~/.config/wreck-it/smoke-<app>.md`.
`Machine`: checked by a test, not shot.

**Grid** (default): a `--row` per state the ticket names, on each device. The page puts before, after and the design on
one line: add the bug with `--before` while reproducing it, and the Figma node with `--platform design`. Say in `--note`
what differs from the design and why; when the design file is on this computer, `design_check.py` finds the texts that
differ and the screens not shot, and the comment lists them with your reasons. `--mark` boxes the spot to look at. A new build starts over with `grid.py reset`.

**Clip**, only when the bug is in an interaction: one point per clip, within `video_max_seconds`. Call
`film.py start` right after the recording starts, `step` and `check` as you act, then `compose`. Give it the raw
recording or picture of the bug (`--before`, or `case.before`): both play side by side. Use `--flash` on
Smoke and cold starts, `--expect-count` when the number of requests matters, and `--zoom` for evidence too small to
read.

**Requests.** Run the proxy with the wire logger. Third-party hosts that would write into a real project are
answered locally, unless the case needs real delivery:

```bash
mitmdump -p 8080 -s $S/wire_log.py --set wire_out=$DIR/wire.jsonl --set wire_stub="$(cat ~/.config/wreck-it/stub-hosts)"
```

**Platforms.** Show platform-specific code on every platform. Show shared logic once; the other cell says
`not filmed: shared JS, same code path`. A small change to a modal, the bottom of the screen or the safe area is
shown on both. Push, camera, biometrics, low RAM and store billing are hand tests on a real phone.

**Crashes.** Keep a watcher on while shooting (`adb logcat -b crash`, new `.ips` files, `pageerror`, service 5xx).
A crash fails the case, whatever the case was.

**A failing case** goes in `bugs_found`; the writer fixes it with a test, rebuilds, and it is shot again. The result
is then `Pass after a fix`, and the note names the build that had the bug.
