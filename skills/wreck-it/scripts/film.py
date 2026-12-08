#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=10"]
# ///
"""Turn a raw screen recording into a clip QA can read without asking: the app on the left, every
request to the hosts you care about on the right (with the fields that matter), the current step and
counters along the bottom, and a result card at the end.

While filming (the verifier calls these as it acts; times are taken from the wall clock):
  film.py start <clips-dir> <CASE-ID> <ios|android>   # right after `record start`
  film.py step  <clips-dir> "Tap Allow all"            # what the shopper does now
  film.py check <clips-dir> "0 requests to Bloomreach" [--fail]   # an Expected, as seen
  film.py count <clips-dir> cart=2 badge=0             # manual counters (wire counters are automatic)

After `record stop`:
  film.py compose <clips-dir> --video raw.mp4 --shows "..." --expected "..." --result Pass \
      --build "6.2.8 (24) OTA 1a2b, commit abc1234" [--wire wire.jsonl] [--hosts 'exponea|firebase'] \
      [--fields consent,action,email_id] [--counter bloomreach=exponea --counter firebase=firebase] \
      [--offset 0.4] [--zoom 0.05,0.02,0.3,0.08@3-9] [--exclude REGEX] [--out <clips-dir>/<CASE>-<platform>.mp4]

--offset: seconds the recording started BEFORE `film.py start` (agent-device prints the start time).
--zoom: small evidence (a notification icon, a badge count) is unreadable at clip size; the inset shows it.
Requests to image/font/CDN hosts are hidden by default (--exclude '' shows them).

wire.jsonl comes from wire_log.py (a mitmdump addon). Needs ffmpeg (no drawtext/libass needed; text is
drawn with Pillow). Exit 1 when the result is not a Pass, so a script can't miss a failing clip.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont

APP_H = 1280
PANEL_W = 780
BAR_H = 170
FPS = 30
END_CARD_S = 4.0
FLASH_S = 1.5  # a new request stays highlighted this long

BG = (17, 19, 24)
FG = (230, 232, 236)
DIM = (140, 146, 158)
HI = (255, 214, 92)
OK = (74, 201, 120)
BAD = (240, 90, 90)


def font(size, mono=False, bold=False):
    cands = (["/System/Library/Fonts/SFNSMono.ttf", "/System/Library/Fonts/Menlo.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"] if mono else
             ["/System/Library/Fonts/SFNS.ttf", "/System/Library/Fonts/Helvetica.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"])
    for c in cands:
        if os.path.exists(c):
            try:
                f = ImageFont.truetype(c, size)
                if bold and not mono:
                    try:
                        f.set_variation_by_name("Bold")
                    except Exception:
                        pass
                return f
            except Exception:
                continue
    return ImageFont.load_default()


# ---------------------------------------------------------------- live log while filming
def cur_path(d):
    return os.path.join(d, ".current")


def live(d):
    p = cur_path(d)
    if not os.path.exists(p):
        sys.exit("no clip in progress: run `film.py start <dir> <CASE> <platform>` first")
    return open(p).read().strip()


def append(d, ev):
    name = live(d)
    with open(os.path.join(d, name + ".events.jsonl"), "a") as f:
        f.write(json.dumps({"t": time.time(), **ev}) + "\n")


# ---------------------------------------------------------------- rendering
def wrap(draw, text, f, width):
    words, lines, line = str(text).split(), [], ""
    for w in words:
        t = (line + " " + w).strip()
        if draw.textlength(t, font=f) <= width:
            line = t
        else:
            if line:
                lines.append(line)
            while draw.textlength(w, font=f) > width and len(w) > 4:  # hard-break long tokens (URLs)
                k = len(w)
                while k > 1 and draw.textlength(w[:k], font=f) > width:
                    k -= 1
                lines.append(w[:k])
                w = w[k:]
            line = w
    if line:
        lines.append(line)
    return lines or [""]


def pick_fields(obj, keys, out, depth=0):
    if depth > 6 or len(out) >= 6:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and not isinstance(v, (dict, list)):
                out.append(f"{k}={v}")
            else:
                pick_fields(v, keys, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:20]:
            pick_fields(v, keys, out, depth + 1)


def wire_line(w, keys):
    path = w.get("path", "")
    if len(path) > 46:
        path = path[:43] + "..."
    head = f"{w.get('method', '?'):<5}{w.get('status', '')!s:>4}  {w.get('host', '')}{path}"
    extra = []
    if keys:
        for body in (w.get("req"), w.get("resp")):
            if not body:
                continue
            try:
                pick_fields(json.loads(body), keys, extra)
            except Exception:
                for k in keys:
                    m = re.search(r'"?%s"?\s*[:=]\s*"?([^",&}\s]{1,40})' % re.escape(k), body)
                    if m:
                        extra.append(f"{k}={m.group(1)}")
    return head, extra


def frame(W, H, app_w, case, platform, t, steps, checks, counts, wires, keys, hosts_label, expected=""):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    x0 = app_w + 24
    pw = W - x0 - 24
    f_h, f_m, f_s = font(26, bold=True), font(19, mono=True), font(17, mono=True)
    # checks: Expected items seen so far
    y = 20
    if expected:
        d.text((x0, y), "Expected", font=f_h, fill=FG)
        y += 38
        for ln in wrap(d, expected, font(20), pw)[:4]:
            d.text((x0, y), ln, font=font(20), fill=(200, 205, 215))
            y += 28
        y += 18
    d.text((x0, y), "Checks", font=f_h, fill=FG)
    y += 40
    for c in checks:
        mark, col = ("PASS", OK) if c["ok"] else ("FAIL", BAD)
        for i, ln in enumerate(wrap(d, c["text"], font(20), pw - 80)):
            if i == 0:
                d.text((x0, y), mark, font=f_m, fill=col)
            d.text((x0 + 70, y), ln, font=font(20), fill=FG)
            y += 28
        y += 4
    if not checks:
        d.text((x0, y), "none yet", font=font(20), fill=DIM)
        y += 30
    # requests
    y += 16
    d.text((x0, y), "Requests" + (f"  ({hosts_label})" if hosts_label else ""), font=f_h, fill=FG)
    y += 42
    line_h = 26
    room = (H - BAR_H - 20 - y)
    blocks = []
    for w in wires:
        head, extra = wire_line(w, keys)
        blocks.append((w, head, extra))
    # newest at the bottom; keep as many as fit
    shown, used = [], 0
    for w, head, extra in reversed(blocks):
        need = line_h * (1 + (1 if extra else 0)) + 6
        if used + need > room:
            break
        shown.append((w, head, extra))
        used += need
    if not blocks:
        d.text((x0, y), "no request yet", font=font(20), fill=DIM)
    for w, head, extra in reversed(shown):
        new = t - w["t"] < FLASH_S
        status = w.get("status") or 0
        col = HI if new else (BAD if isinstance(status, int) and status >= 400 else FG)
        stamp = f"{w['rel']:6.1f}s "
        d.text((x0, y), stamp, font=f_s, fill=DIM)
        d.text((x0 + 92, y), head[: int(pw / 10.5)], font=f_s, fill=col)
        y += line_h
        if extra:
            d.text((x0 + 92, y), "  ".join(extra)[: int(pw / 10.5)], font=f_s, fill=HI if new else (120, 190, 255))
            y += line_h
        y += 6
    # bottom bar: case + step + counters
    by = H - BAR_H
    d.rectangle([0, by, W, H], fill=(28, 31, 40))
    d.text((24, by + 16), f"{case}  ·  {platform}  ·  {t:5.1f}s", font=font(24, mono=True), fill=DIM)
    step = steps[-1]["text"] if steps else "start"
    sl = wrap(d, f"Step {len(steps)}: {step}" if steps else step, font(34, bold=True), W - 48 - 420)
    for i, ln in enumerate(sl[:2]):
        d.text((24, by + 54 + i * 44), ln, font=font(34, bold=True), fill=FG)
    cx = W - 420
    for i, (k, v) in enumerate(list(counts.items())[:4]):
        d.text((cx + (i % 2) * 210, by + 20 + (i // 2) * 70), str(k), font=font(20), fill=DIM)
        d.text((cx + (i % 2) * 210, by + 44 + (i // 2) * 70), str(v), font=font(32, bold=True), fill=FG)
    return img


def end_card(W, H, case, platform, shows, expected, result, build, checks, note):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    ok = result.lower().startswith("pass")
    col = OK if ok else BAD
    d.rectangle([0, 0, W, 16], fill=col)
    y = 80
    d.text((60, y), f"{case} · {platform}", font=font(36, mono=True), fill=DIM)
    y += 70
    d.text((60, y), result.upper(), font=font(96, bold=True), fill=col)
    y += 140
    for label, text in (("What it shows", shows), ("Expected", expected), ("Build", build), ("Note", note)):
        if not text:
            continue
        d.text((60, y), label, font=font(26), fill=DIM)
        y += 38
        for ln in wrap(d, text, font(32), W - 120)[:5]:
            d.text((60, y), ln, font=font(32), fill=FG)
            y += 44
        y += 24
    if checks:
        d.text((60, y), "Checks", font=font(26), fill=DIM)
        y += 38
        for c in checks[:10]:
            d.text((60, y), "PASS" if c["ok"] else "FAIL", font=font(26, mono=True), fill=OK if c["ok"] else BAD)
            for i, ln in enumerate(wrap(d, c["text"], font(28), W - 220)[:2]):
                d.text((160, y + i * 36), ln, font=font(28), fill=FG)
            y += 36 * min(2, len(wrap(d, c["text"], font(28), W - 220))) + 8
    return img


def probe(video):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                   "stream=width,height:format=duration", "-of", "json", video], text=True)
    j = json.loads(out)
    s = j["streams"][0]
    return int(s["width"]), int(s["height"]), float(j["format"]["duration"])


SENSITIVE = re.compile(r"[?&](access_?token|id_?token|refresh_?token|token|password|passwd|secret|api_?key|email|phone)=[^&]{6,}", re.I)


def auto_checks(a, wires, counters, dur):
    """Checks no agent has to remember: request counts, secrets on the wire, flashes."""
    out = []
    for spec in a.expect_count:
        m = re.match(r"(.+?)(==|<=|>=)(\d+)$", spec)
        if not m:
            sys.exit(f"--expect-count {spec!r}: use label==N, label<=N or label>=N")
        label, op, n = m.group(1), m.group(2), int(m.group(3))
        rx = dict(counters).get(label)
        if rx is None:
            sys.exit(f"--expect-count {label}: no --counter {label}=<regex>")
        got = sum(1 for w in wires if rx.search(w.get("host", "") + w.get("path", "")))
        ok = {"==": got == n, "<=": got <= n, ">=": got >= n}[op]
        out.append({"k": "check", "t": dur, "ok": ok, "text": f"{label}: {got} request(s), expected {op}{n}"})
    if a.wire and not a.no_wire_scan:
        bad = [w for w in wires if w.get("scheme") == "http" or SENSITIVE.search(w.get("path", ""))]
        if bad:
            w = bad[0]
            out.append({"k": "check", "t": dur, "ok": False,
                        "text": f"Wire: {len(bad)} request(s) with plain http or a secret in the URL, first {w.get('host')}{w.get('path', '')[:60]}"})
    if a.flash:
        here = os.path.dirname(os.path.abspath(__file__))
        r = subprocess.run([sys.executable, os.path.join(here, "visual_watch.py"), a.video], capture_output=True, text=True)
        txt = (r.stdout + r.stderr).strip().splitlines()
        out.append({"k": "check", "t": dur, "ok": r.returncode == 0,
                    "text": "No white or black flash" if r.returncode == 0 else f"Flash: {txt[-1] if txt else 'see visual_watch'}"})
    return out


def file_sha256(p):
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def parse_zoom(z, dur):
    """x,y,w,h as fractions of the recording (0-1), optionally @t1-t2 in seconds of the clip."""
    box, _, when = z.partition("@")
    x, y, w, h = (float(v) for v in box.split(","))
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 - x + 1e-9 and 0 < h <= 1 - y + 1e-9):
        sys.exit(f"--zoom {z}: x,y,w,h are fractions of the recording and the box must fit inside it")
    t1, t2 = (float(v) for v in when.split("-")) if when else (0.0, dur)
    if w < 0.02 or h < 0.02 or not 0 <= t1 < t2:
        sys.exit(f"--zoom {z}: the box must be at least 0.02 wide and high, and t1 < t2")
    return x, y, w, h, t1, t2


# Static files say nothing about the fix and bury the requests that do. Only GETs, the extension of the path
# without its query, and CDN hosts that serve nothing but files; generic CDNs (CloudFront, Fastly) front APIs too.
STATIC_PATH = re.compile(r"\.(png|jpe?g|gif|webp|avif|heic|svg|ico|bmp|woff2?|ttf|otf|eot|css|map|mp4|m3u8|webm|mp3)$", re.I)
STATIC_HOST = re.compile(r"^(cdn|static|img|images|fonts)\d*\.|(^|\.)(cdn\.shopify\.com|shopifycdn\.net|cloudinary\.com|"
                         r"imgix\.net|fonts\.googleapis\.com|fonts\.gstatic\.com|gravatar\.com)$", re.I)


def static_request(w):
    if str(w.get("method", "GET")).upper() not in ("GET", "HEAD"):
        return False
    path = w.get("path", "").split("?", 1)[0]
    return bool(STATIC_PATH.search(path) or (STATIC_HOST.search(w.get("host", "")) and "/api" not in path))


def video_cap():
    """video_max_seconds in ~/.config/wreck-it/config.json: the longest recording a clip may hold."""
    try:
        v = json.load(open(os.path.expanduser("~/.config/wreck-it/config.json"))).get("video_max_seconds")
        return float(v) if v else None
    except Exception:
        return None


def compose(a):
    d = a.dir
    name = a.name or live(d)
    case, platform = name.rsplit("-", 1)
    meta = json.load(open(os.path.join(d, name + ".json")))
    t0 = meta["t0"] - a.offset  # the recording began `offset` seconds before `start`: video 0 is earlier
    events = [json.loads(l) for l in open(os.path.join(d, name + ".events.jsonl"))] if os.path.exists(
        os.path.join(d, name + ".events.jsonl")) else []
    vw, vh, dur = probe(a.video)
    cap = video_cap()
    if cap and dur > cap + 0.5:
        sys.exit(f"the recording is {dur:.0f}s; video_max_seconds in config.json is {cap}: one point per video, "
                 f"trim it (ffmpeg -ss/-t) or show the screens in a grid (grid.py)")
    app_w = int(round(vw * APP_H / vh / 2)) * 2
    W, H = app_w + PANEL_W, APP_H + BAR_H
    hosts = re.compile(a.hosts) if a.hosts else None
    # auto: hide static GETs unless --hosts already picks what to show; '' shows all; else a regex over host+path
    exclude = (static_request if a.exclude == "auto" and not hosts else None if a.exclude in ("auto", "")
               else re.compile(a.exclude, re.I).search)
    counters = [(c.split("=", 1)[0], re.compile(c.split("=", 1)[1])) for c in a.counter]
    wires = []
    if a.wire and os.path.exists(a.wire):
        for l in open(a.wire):
            try:
                w = json.loads(l)
            except Exception:
                continue
            rel = w["ts"] - t0
            if rel < -0.5 or rel > dur + 0.5:
                continue
            if hosts and not hosts.search(w.get("host", "")):
                continue
            if exclude and (exclude(w) if exclude is static_request else exclude(w.get("host", "") + w.get("path", ""))):
                continue
            w["t"] = w["rel"] = max(0.0, rel)
            wires.append(w)
    wires.sort(key=lambda w: w["t"])
    for e in events:
        e["t"] = max(0.0, e["t"] - t0)
    keys = [k for k in (a.fields or "").split(",") if k]
    # change points, exact (rounding could put a point just before its own event, which then shows a frame late)
    pts = {0.0}
    for e in events:
        pts.add(e["t"])
    for w in wires:
        pts.add(w["t"])
        pts.add(w["t"] + FLASH_S)
    pts = sorted(p for p in pts if p < dur)
    # points closer than 0.2 s share one frame: it starts at the first and already shows the state of the
    # last, so a step never waits for the next change point to appear
    merged, at = [], []
    for p in pts:
        if not merged or p - merged[-1] >= 0.2:
            merged.append(p)
            at.append(p)
        else:
            at[-1] = p
    tmp = tempfile.mkdtemp(prefix="film-")
    lst = []
    checks_all = []
    for i, (start, p) in enumerate(zip(merged, at)):
        steps = [e for e in events if e["k"] == "step" and e["t"] <= p]
        checks = [e for e in events if e["k"] == "check" and e["t"] <= p]
        counts = {}
        for k, rx in counters:
            counts[k] = sum(1 for w in wires if w["t"] <= p and rx.search(w.get("host", "") + w.get("path", "")))
        for e in events:
            if e["k"] == "count" and e["t"] <= p:
                counts.update(e["v"])
        ws = [w for w in wires if w["t"] <= p]
        img = frame(W, H, app_w, case, platform, p, steps, checks, counts, ws, keys, a.hosts_label or a.hosts or "", a.expected)
        f = os.path.join(tmp, f"f{i:05d}.png")
        img.save(f)
        nxt = merged[i + 1] if i + 1 < len(merged) else dur
        lst.append(f"file '{f}'\nduration {max(0.04, nxt - start):.3f}")
        checks_all = checks
    lst.append(f"file '{f}'")
    open(os.path.join(tmp, "list.txt"), "w").write("\n".join(lst) + "\n")
    checks_all = [e for e in events if e["k"] == "check"]
    checks_all += auto_checks(a, wires, counters, dur)
    result = a.result
    if any(not c["ok"] for c in checks_all) and result.lower().startswith("pass"):
        bad = "; ".join(c["text"] for c in checks_all if not c["ok"])
        sys.exit(f"failed check(s) on this clip but --result says Pass: {bad}")
    end = end_card(W, H, case, platform, a.shows, a.expected, result, a.build, checks_all, a.note)
    endf = os.path.join(tmp, "end.png")
    end.save(endf)
    out = a.out or os.path.join(d, f"{name}.mp4")
    zooms = [parse_zoom(z, dur) for z in a.zoom]
    n = len(zooms)
    fc = (f"[0:v]fps={FPS},format=yuv420p,setsar=1[c];"
          f"[1:v]fps={FPS},setsar=1,split={n + 1}[raw]" + "".join(f"[zs{i}]" for i in range(n)) + ";"
          f"[raw]scale={app_w}:{APP_H},format=yuv420p[app];")
    # an inset: the region cut from the full-resolution recording, enlarged in the request panel, with the
    # same region boxed on the app, while it is on screen
    zw, zh = PANEL_W - 48, APP_H * 9 // 20  # the lower part of the panel: the requests above stay readable
    for i, (x, y, w, h, t1, t2) in enumerate(zooms):
        fc += (f"[zs{i}]crop=trunc(iw*{w}/2)*2:trunc(ih*{h}/2)*2:trunc(iw*{x}/2)*2:trunc(ih*{y}/2)*2,"
               f"scale={zw}:{zh}:force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p,"
               f"pad=iw+8:ih+8:4:4:color=0xFFD65C[z{i}];")
    fc += "[c][app]overlay=0:0:shortest=1[m0];"
    for i, (x, y, w, h, t1, t2) in enumerate(zooms):
        en = f"enable='between(t,{t1:.3f},{t2:.3f})'"
        fc += (f"[m{i}]drawbox=x={int(x * app_w)}:y={int(y * APP_H)}:w={int(w * app_w)}:h={int(h * APP_H)}:"
               f"color=0xFFD65C:t=5:{en}[b{i}];"
               f"[b{i}][z{i}]overlay={app_w + 20}:{APP_H}-h-16:{en}[m{i + 1}];")
    fc += (f"[m{n}]trim=duration={dur:.3f},setpts=PTS-STARTPTS[main];"
           f"[2:v]fps={FPS},format=yuv420p,setsar=1,trim=duration={END_CARD_S}[end];"
           f"[main][end]concat=n=2:v=1:a=0[v]")
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(tmp, "list.txt"),
           "-i", a.video, "-loop", "1", "-t", str(END_CARD_S), "-i", endf,
           "-filter_complex", fc, "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
           "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    meta.update({"clip": out, "result": result, "shows": a.shows, "expected": a.expected, "build": a.build,
                 "checks": [{"text": c["text"], "ok": c["ok"]} for c in checks_all], "requests": len(wires),
                 "composed": time.time(), "sha256": file_sha256(out), "seconds": round(dur, 2)})
    json.dump(meta, open(os.path.join(d, name + ".json"), "w"), indent=1)
    if os.path.exists(cur_path(d)) and open(cur_path(d)).read().strip() == name:
        os.remove(cur_path(d))
    print(out)
    return 0 if result.lower().startswith("pass") else 1


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("dir")
    s.add_argument("case")
    s.add_argument("platform", choices=["ios", "android", "web", "api", "desktop"])
    s = sub.add_parser("step")
    s.add_argument("dir")
    s.add_argument("text")
    s = sub.add_parser("check")
    s.add_argument("dir")
    s.add_argument("text")
    s.add_argument("--fail", action="store_true")
    s = sub.add_parser("count")
    s.add_argument("dir")
    s.add_argument("pairs", nargs="+")
    s = sub.add_parser("compose")
    s.add_argument("dir")
    s.add_argument("--name", help="<CASE>-<platform>; default the clip in progress")
    s.add_argument("--video", required=True)
    s.add_argument("--shows", required=True)
    s.add_argument("--expected", required=True)
    s.add_argument("--result", required=True)
    s.add_argument("--build", required=True)
    s.add_argument("--note", default="")
    s.add_argument("--wire")
    s.add_argument("--hosts", help="regex of hosts to show; default all")
    s.add_argument("--hosts-label")
    s.add_argument("--exclude", default="auto", help="regex over host+path of requests to hide; default (auto, off "
                   "with --hosts): GETs of images, fonts, styles, media and file-only CDN hosts; '' shows everything")
    s.add_argument("--zoom", action="append", default=[], metavar="x,y,w,h[@t1-t2]",
                   help="enlarge this region of the recording (fractions 0-1) in the panel, boxed on the app, "
                        "from t1 to t2 s (default the whole clip); for small key evidence (an icon, a badge)")
    s.add_argument("--fields", help="comma list of body keys to print under a request")
    s.add_argument("--counter", action="append", default=[], help="label=regex over host+path, counted live")
    s.add_argument("--offset", type=float, default=0.0, help="seconds the recording started before `start`")
    s.add_argument("--expect-count", action="append", default=[],
                   help="label==N, label<=N or label>=N over a --counter; a miss adds a failed check")
    s.add_argument("--flash", action="store_true", help="run visual_watch on the video (Smoke and cold starts)")
    s.add_argument("--no-wire-scan", action="store_true", help="skip the plain-http / secret-in-URL scan")
    s.add_argument("--out")
    a = p.parse_args()
    if a.cmd == "start":
        os.makedirs(a.dir, exist_ok=True)
        name = f"{a.case}-{a.platform}"
        open(cur_path(a.dir), "w").write(name)
        ev = os.path.join(a.dir, name + ".events.jsonl")
        if os.path.exists(ev):
            os.remove(ev)
        json.dump({"case": a.case, "platform": a.platform, "t0": time.time()},
                  open(os.path.join(a.dir, name + ".json"), "w"))
        print(name)
    elif a.cmd == "step":
        append(a.dir, {"k": "step", "text": a.text})
    elif a.cmd == "check":
        append(a.dir, {"k": "check", "text": a.text, "ok": not a.fail})
    elif a.cmd == "count":
        append(a.dir, {"k": "count", "v": dict(x.split("=", 1) for x in a.pairs)})
    elif a.cmd == "compose":
        sys.exit(compose(a))


if __name__ == "__main__":
    main()
