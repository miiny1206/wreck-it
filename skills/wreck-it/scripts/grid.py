#!/usr/bin/env python3
"""Screenshot grid: the evidence for a case when nothing in it is an interaction. One page per case: for each state
(market, language, guest or signed in) the devices stand next to each other, and each device shows before, after and
the design side by side. A video is for a bug that lives in an interaction (film.py); everything else is a grid.

While shooting (the verifier takes each screenshot with the device tool, then adds it):
  grid.py add <grids-dir> <CASE-ID> --row "NL, guest" --device "Pixel 360dp" --platform android --shot s.png \
      [--note "price wraps to 2 lines"] [--mark 0.1,0.4,0.8,0.1] [--fail]
  grid.py add ... --before        the same screen on base, shot while reproducing the bug: it stands left of the after
  grid.py add ... --device Figma --platform design [--node 31:5467]   the design of this state: it stands right of the
      after. --node says which frame it is, so design_check.py can compare the texts; without --shot the picture is
      taken from the ticket's design file

--mark x,y,w,h (fractions of the picture) boxes the part to look at. On a --note say what to see, or what differs
from the design and why.

A new build (another commit or OTA) starts over: `grid.py reset <grids-dir> <CASE-ID>` drops the after shots and keeps
before and design (`--all` drops them too). `add` refuses an after shot until `verdict.py prove` passed at the commit
of the qa.json above the folder; `compose` refuses a --build that is not the one in that qa.json.

Then:
  grid.py compose <grids-dir> <CASE-ID> --result Pass [--row-result "NL, guest=Pass"] [--note "..."]
      --shows, --expected and --build come from qa.json; give them when there is none.

compose writes <grids-dir>/<CASE-ID>.html (one file, the screenshots inside it, so it uploads as is) and
<grids-dir>/<CASE-ID>.json, the record verdict.py reads: the page's sha256, the build, the result, the platforms the
after shots cover, when the first was taken (a copy sits inside the page). Point the case's `grid` at the .json.
Exit 1 when the result is not a Pass; a shot added with --fail and --result Pass stops the compose, so a failing
screen can not ship as a pass. The page is drawn with html-kit v2, the same kit_url report.py uses
(~/.config/wreck-it/config.json or $WRECKIT_KIT_URL). Needs ffmpeg to shrink the screenshots (without it they go in
at full size).
"""
import argparse
import base64
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import run_state  # noqa: E402

E = html.escape
APP_PLATFORMS = ("ios", "android", "web", "desktop")


def shots_path(d, case):
    return os.path.join(d, case + ".shots.jsonl")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def add(a):
    if a.platform == "design" and a.node and not a.shot:
        a.shot = from_design(a)
    if not os.path.isfile(a.shot) or os.path.getsize(a.shot) == 0:
        sys.exit(f"no screenshot at {a.shot}")
    if a.before and a.platform == "design":
        sys.exit("--before is a screen of the app on base; a design has no before")
    if not a.before and a.platform != "design":
        why = run_state.too_old(a.dir, os.path.getmtime(a.shot))
        if why:
            sys.exit(why)
    if a.mark:
        parse_mark(a.mark)
    keep = os.path.join(a.dir, a.case)
    os.makedirs(keep, exist_ok=True)
    n = max([int(m.group(1)) for m in (re.match(r"(\d+)\.", f) for f in os.listdir(keep)) if m], default=0)
    dst = os.path.join(keep, f"{n + 1:02d}{os.path.splitext(a.shot)[1] or '.png'}")
    shutil.copyfile(a.shot, dst)
    rec = {"row": a.row, "device": a.device, "platform": a.platform, "file": os.path.relpath(dst, a.dir),
           "sha256": sha256(dst), "note": a.note, "ok": not a.fail,
           "side": "design" if a.platform == "design" else "before" if a.before else "after", "mark": a.mark,
           "node": a.node.replace("-", ":"),
           # the earlier of when it was added and the file's own time: an old screenshot added today is old
           "at": min(time.time(), os.path.getmtime(a.shot))}
    if a.text:
        if not os.path.isfile(a.text):
            sys.exit(f"no screen dump at {a.text}")
        rec["text"] = os.path.splitext(rec["file"])[0] + ".txt"
        shutil.copyfile(a.text, os.path.join(a.dir, rec["text"]))
    with open(shots_path(a.dir, a.case), "a") as f:
        f.write(json.dumps(rec) + "\n")
    print(dst)


def from_design(a):
    """The picture of a frame, exported from the design file the ticket names."""
    import design_check as D
    qa = run_state.load(a.dir) or {}
    tid = run_state.case_of(a.dir, a.case).get("ticket")
    src = next((x for x in (D.source(t, D.config()) for t in qa.get("tickets", []) if tid in (None, t["id"])) if x), None)
    if not src:
        sys.exit("--shot missing, and the ticket names no design file (tickets[].design.file)")
    out = os.path.join(tempfile.mkdtemp(prefix="design-"), "frame.png")
    r = subprocess.run(["openpencil", "export", src[0], "-f", "png", "--node", a.node.replace("-", ":"), "--scale", "2", "-o", out],
                       capture_output=True, text=True)
    if not os.path.isfile(out):
        sys.exit(f"openpencil could not export {a.node}: {(r.stderr or r.stdout)[-300:]}")
    return out


def shrink(src, tmp, mark="", height=1100):
    """A JPEG at most 1100 px tall: a phone screen stays readable, fifteen of them stay a few MB. The mark is
    drawn into the picture, so it is still there at full size."""
    out = os.path.join(tmp, hashlib.sha1(src.encode()).hexdigest() + ".jpg")
    box = ""
    if mark:
        x, y, w, h = parse_mark(mark)
        box = f",drawbox=x=iw*{x}:y=ih*{y}:w=iw*{w}:h=ih*{h}:color=0xE5484D:t=6"
    if shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", f"scale=-2:'min({height},ih)'" + box,
                            "-q:v", "4", out], capture_output=True)
        if r.returncode == 0 and os.path.exists(out):
            return out, "image/jpeg"
    ext = os.path.splitext(src)[1].lower()
    return src, {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext, "image/png")


def kit_url():
    """html-kit v2 base URL, the same one report.py uses: $WRECKIT_KIT_URL, else "kit_url" in
    ~/.config/wreck-it/config.json."""
    url = os.environ.get("WRECKIT_KIT_URL")
    if not url:
        try:
            url = json.load(open(os.path.expanduser("~/.config/wreck-it/config.json"))).get("kit_url")
        except Exception:
            url = None
    if not url:
        sys.exit("set kit_url in ~/.config/wreck-it/config.json (or $WRECKIT_KIT_URL): the html-kit v2 base URL")
    return url.rstrip("/")


def tone(result):
    r = str(result).lower()
    return "success" if r == "pass" else "warning" if r.startswith("pass") else "danger"


def parse_mark(m):
    try:
        x, y, w, h = (float(v) for v in m.split(","))
    except ValueError:
        sys.exit(f"--mark {m}: x,y,w,h as fractions of the picture, like 0.1,0.4,0.8,0.1")
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 - x + 1e-9 and 0 < h <= 1 - y + 1e-9):
        sys.exit(f"--mark {m}: fractions of the picture, and the box must fit inside it")
    return x, y, w, h


def side(s):
    """before, after or design; a shot added by an older grid.py has only its platform."""
    return s.get("side") or ("design" if s["platform"] == "design" else "after")


SIDES = {"before": "Before", "after": "After", "design": "Design"}
CSS = """
.states{display:flex;flex-wrap:wrap;gap:var(--space-xl);align-items:flex-start}
.state{display:flex;flex-direction:column;gap:var(--space-sm);max-width:100%}
.line{display:flex;flex-wrap:wrap;gap:var(--space-lg);align-items:flex-start}
.device{display:flex;flex-direction:column;gap:var(--space-sm);max-width:100%}
.sides{display:grid;gap:var(--space-sm);align-items:start}
.shot{display:flex;flex-direction:column;gap:var(--space-xs)}
"""
TITLE_END = ' slot="title-end"'
PAGE_W = 1290  # what a wide kit page leaves for content on a laptop


def fit(n, groups, wide):
    """Picture width so one state stands on one line: as large as the free width allows, never too small to read."""
    lo, hi = (360, 620) if wide else (150, 280)
    return max(lo, min(hi, int((PAGE_W - 8 * (n - groups) - 24 * (groups - 1)) / max(n, 1))))


def columns(n, width):
    """Pictures of one device share a line and shrink together on a phone: a comparison never wraps apart."""
    return f"grid-template-columns:repeat({n},minmax(0,{width}px))"


def picture(a, s, alt, tmp):
    f, mime = shrink(os.path.join(a.dir, s["file"]), tmp, s.get("mark"))
    data = base64.b64encode(open(f, "rb").read()).decode()
    return f'<x-image frame alt="{E(alt)}" src="data:{mime};base64,{data}"></x-image>'


def shot_html(a, s, label, alt, tmp):
    chips = {"before": "warning", "after": "success", "design": "accent"}
    head = f'<div><x-chip size="sm" tone="{chips[side(s)] if s["ok"] else "danger"}">{E(label)}</x-chip></div>' if label else ""
    note = ""
    if not s["ok"]:
        note += '<x-text tone="danger" size="sm">Misses Expected</x-text>'
    if s["note"]:
        note += f'<x-text color="muted" size="sm">{E(s["note"])}</x-text>'
    return f'<div class="shot">{head}{picture(a, s, alt, tmp)}{note}</div>'


def compose(a):
    p = shots_path(a.dir, a.case)
    if not os.path.exists(p):
        sys.exit(f"no shots for {a.case}: `grid.py add` first")
    case = run_state.case_of(a.dir, a.case)
    a.shows = a.shows or case.get("qa_text") or case.get("shows")
    a.expected = a.expected or case.get("expected")
    a.build = a.build or run_state.build_text(a.dir)
    for k in ("shows", "expected", "build"):
        if not getattr(a, k):
            sys.exit(f"--{k} missing, and no qa.json above {a.dir} has it for {a.case}")
    bad = run_state.wrong_build(a.dir, a.case, a.build)
    if bad:
        sys.exit(bad)
    shots = [json.loads(l) for l in open(p) if l.strip()]
    for s in shots:
        f = os.path.join(a.dir, s["file"])
        if not os.path.exists(f) or sha256(f) != s["sha256"]:
            sys.exit(f"{s['file']} changed or went missing after `add`")
    app = [s for s in shots if side(s) == "after"]
    if not app:
        sys.exit(f"{a.case}: only before or design shots; the fix itself is not shown")
    old = run_state.too_old(a.dir, min(s["at"] for s in app))
    if old:
        sys.exit(f"{a.case}: {old}. `grid.py reset` clears the old ones")
    failed = [s for s in app if not s["ok"]]
    if failed and a.result.lower().startswith("pass"):
        sys.exit("failing shot(s) but --result says Pass: " + "; ".join(f"{s['row']} / {s['device']}: {s['note']}"
                                                                         for s in failed))
    was = {(s["row"], s["device"], s["sha256"]) for s in shots if side(s) == "before"}
    same = [s for s in app if (s["row"], s["device"], s["sha256"]) in was and not s["note"]]
    if same:
        sys.exit("before and after are the same picture: " + "; ".join(f"{s['row']} / {s['device']}" for s in same)
                 + ". Shoot the right one, or say with --note why nothing changes on this screen")
    rows = list(dict.fromkeys(s["row"] for s in shots))
    row_res = dict(x.split("=", 1) for x in a.row_result)
    has = {side(s) for s in shots}
    compares = len(has) > 1
    wide = any(s["platform"] in ("web", "desktop") for s in app)
    tmp = tempfile.mkdtemp(prefix="grid-")
    body = []
    try:
        for r in rows:
            mine = [s for s in shots if s["row"] == r]
            groups = [(d, [s for k in ("before", "after") for s in mine if s["device"] == d and side(s) == k])
                      for d in dict.fromkeys(s["device"] for s in mine if side(s) != "design")]
            # the design stands once at the end of the line: before, after, design
            groups += [(d, [s for s in mine if s["device"] == d and side(s) == "design"])
                       for d in dict.fromkeys(s["device"] for s in mine if side(s) == "design")]
            width = fit(len(mine), len(groups), wide) if compares else 420 if wide else 190
            blocks = []
            for d, here in groups:
                n = {k: sum(1 for s in here if side(s) == k) for k in SIDES}
                seen, pics = dict.fromkeys(SIDES, 0), []
                for s in here:
                    k = side(s)
                    seen[k] += 1
                    label = "" if not compares and n[k] == 1 else (SIDES[k] if compares else "Step") + (f" {seen[k]}" if n[k] > 1 else "")
                    pics.append(shot_html(a, s, label, f"{r}, {s['device']}, {SIDES[k].lower()}", tmp))
                blocks.append(f'<div class="device"><x-text type="strong">{E(d)}</x-text>'
                              f'<div class="sides" style="{columns(len(pics), width)}">{"".join(pics)}</div></div>')
            body.append((r, row_res.get(r, ""), "".join(blocks)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    chip_ = lambda rr, slot="": f'<x-chip{slot} size="sm" tone="{tone(rr)}">{E(rr)}</x-chip>' if rr else ""
    if len(rows) > 2 and compares:  # one state per tab: the comparison stays on one screen
        screens = '<x-tabs accessibilityLabel="State">' + "".join(
            f'<x-tab heading="{E(r + ("" if not rr or tone(rr) == "success" else ": " + rr))}">'
            f'<div class="line">{html_}</div></x-tab>' for r, rr, html_ in body) + "</x-tabs>"
    elif compares:
        screens = "".join(f'<x-section heading="{E(r)}">{chip_(rr, TITLE_END)}'
                          f'<div class="line">{html_}</div></x-section>' for r, rr, html_ in body)
    else:  # plain screens: the states follow each other on the line
        screens = '<div class="states">' + "".join(
            f'<div class="state"><div><x-text type="strong" size="lg">{E(r)}</x-text> {chip_(rr)}</div>'
            f'<div class="line">{html_}</div></div>' for r, rr, html_ in body) + "</div>"
    ok = a.result.lower().startswith("pass")
    # the record also goes inside the page, so verdict.py sees an edit to either; first_shot lets it refuse
    # screenshots taken before the commit (before and design may be older: they are the reference, not the build)
    rec = {"case": a.case, "shows": a.shows, "expected": a.expected, "result": a.result, "build": a.build,
           "note": a.note, "rows": rows, "devices": list(dict.fromkeys(s["device"] for s in app)),
           "design": list(dict.fromkeys(s["device"] for s in shots if side(s) == "design")),
           "before": sum(1 for s in shots if side(s) == "before"),
           "platforms": sorted({s["platform"] for s in app if s["platform"] in APP_PLATFORMS}),
           "shots": len(app), "first_shot": min((s["at"] for s in app), default=None), "failed": len(failed),
           # report.py draws its comparison from these, so nobody picks pictures by hand
           "pictures": [{k: s.get(k) for k in ("row", "device", "platform", "file", "note", "mark", "ok", "node", "text")} | {"side": side(s)}
                        for s in shots]}
    inner = json.dumps(rec).replace("</", "<\\/")
    title = f"{a.case}: {a.shows}"
    KIT = kit_url()
    note = f"<p>{E(a.note)}</p>" if a.note else ""
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
<link rel="stylesheet" href="{KIT}/kit.css"><script src="{KIT}/kit.js" defer></script>
<style>{CSS}</style>
</head><body><x-page width="wide" heading="{E(title)}" description="Expected: {E(a.expected)}">
<x-chip slot="title-end" tone="{tone(a.result)}" variant="solid">{E(a.result)}</x-chip>
{note}{screens}
<x-text color="muted" size="sm">Build {E(a.build)}. Click a picture to see it full size.</x-text>
</x-page>
<script type="application/json" id="grid-record">{inner}</script></body></html>
"""
    out = os.path.join(a.dir, a.case + ".html")
    open(out, "w").write(page)
    rec = {**rec, "page": os.path.basename(out), "sha256": sha256(out), "composed": time.time()}
    json.dump(rec, open(os.path.join(a.dir, a.case + ".json"), "w"), indent=1)
    print(out)
    return 0 if ok else 1


def reset(a):
    """A new build is shot from scratch, never on top of the old shots. Before and design show no build of the
    fix, so they stay unless --all."""
    p, keep = shots_path(a.dir, a.case), []
    if os.path.exists(p) and not a.all:
        keep = [s for s in (json.loads(l) for l in open(p) if l.strip()) if side(s) != "after"]
    d = os.path.join(a.dir, a.case)
    names = {os.path.basename(s[k]) for s in keep for k in ("file", "text") if s.get(k)}
    for f in os.listdir(d) if os.path.isdir(d) else []:
        if f not in names:
            os.remove(os.path.join(d, f))
    for f in (p, os.path.join(a.dir, a.case + ".html"), os.path.join(a.dir, a.case + ".json")):
        if os.path.exists(f):
            os.remove(f)
    if keep:
        with open(p, "w") as f:
            f.writelines(json.dumps(s) + "\n" for s in keep)
    elif os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
    print(f"{a.case}: " + (f"kept {len(keep)} before and design shot(s)" if keep else "no shots"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add")
    s.add_argument("dir"); s.add_argument("case")
    s.add_argument("--row", required=True, help="the state: market, language, guest or signed in")
    s.add_argument("--device", required=True, help='e.g. "Pixel 360dp, font 1.3" or "iPhone SE"; "Figma" for a design column')
    s.add_argument("--platform", required=True, choices=list(APP_PLATFORMS) + ["design"])
    s.add_argument("--shot", default="")
    s.add_argument("--node", default="", help="design only: the frame's id in the design file")
    s.add_argument("--text", default="", help="the screen's text (an accessibility dump), better than reading it off the picture")
    s.add_argument("--note", default="")
    s.add_argument("--fail", action="store_true", help="this screen does not meet Expected")
    s.add_argument("--before", action="store_true", help="this is the screen on base, before the fix")
    s.add_argument("--mark", default="", metavar="x,y,w,h", help="box the part to look at (fractions 0-1)")
    s = sub.add_parser("compose")
    s.add_argument("dir"); s.add_argument("case")
    s.add_argument("--shows", default=""); s.add_argument("--expected", default="")
    s.add_argument("--result", required=True); s.add_argument("--build", default="")
    s.add_argument("--row-result", action="append", default=[], metavar="ROW=RESULT")
    s.add_argument("--note", default="")
    s = sub.add_parser("reset")
    s.add_argument("dir"); s.add_argument("case")
    s.add_argument("--all", action="store_true", help="drop the before and design shots too")
    a = ap.parse_args()
    if a.cmd in ("add", "reset"):
        (add if a.cmd == "add" else reset)(a)
        return 0
    return compose(a)


if __name__ == "__main__":
    sys.exit(main())
