# Evidence: grid and clip in detail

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

