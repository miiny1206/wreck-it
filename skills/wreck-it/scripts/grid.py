#!/usr/bin/env python3
"""Screenshot grid: the evidence for a case when nothing in it is an interaction. One row per state (market,
language, guest or signed in), one column per device, one page QA reads in a minute instead of a video per
state. A video is for a bug that lives in an interaction (film.py); everything else is a grid.

While shooting (the verifier takes each screenshot with the device tool, then adds it):
  grid.py add <grids-dir> <CASE-ID> --row "NL, guest" --device "Pixel 360dp" --platform android --shot s.png \
      [--note "price wraps to 2 lines"] [--fail]
  grid.py add <grids-dir> <CASE-ID> --row "NL, guest" --device Figma --platform design --shot node.png
      (a design column: the Figma node or the web page the ticket names, placed beside the app)

A new build (another commit or OTA) starts over: `grid.py reset <grids-dir> <CASE-ID>`; verdict.py refuses
a grid that holds a screenshot taken before the commit.

Then:
  grid.py compose <grids-dir> <CASE-ID> --shows "..." --expected "..." --result Pass \
      --build "6.2.8-30 OTA 1a2b3c, commit abc1234" [--row-result "NL, guest=Pass"] [--note "..."]

compose writes <grids-dir>/<CASE-ID>.html (one file, the screenshots inside it, so it uploads as is) and
<grids-dir>/<CASE-ID>.json, the record verdict.py reads: the page's sha256, the build, the result, the
platforms the shots cover, when the first shot was taken (a copy sits inside the page). Point the case's `grid` at the .json. Exit 1 when the result is not a Pass; a
shot added with --fail and --result Pass stops the compose, so a failing screen can not ship as a pass.
Needs ffmpeg to shrink the screenshots (without it they go in at full size).
"""
import argparse
import base64
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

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
    if not os.path.isfile(a.shot) or os.path.getsize(a.shot) == 0:
        sys.exit(f"no screenshot at {a.shot}")
    keep = os.path.join(a.dir, a.case)
    os.makedirs(keep, exist_ok=True)
    n = sum(1 for _ in open(shots_path(a.dir, a.case))) if os.path.exists(shots_path(a.dir, a.case)) else 0
    dst = os.path.join(keep, f"{n + 1:02d}{os.path.splitext(a.shot)[1] or '.png'}")
    shutil.copyfile(a.shot, dst)
    rec = {"row": a.row, "device": a.device, "platform": a.platform, "file": os.path.relpath(dst, a.dir),
           "sha256": sha256(dst), "note": a.note, "ok": not a.fail,
           # the earlier of when it was added and the file's own time: an old screenshot added today is old
           "at": min(time.time(), os.path.getmtime(a.shot))}
    with open(shots_path(a.dir, a.case), "a") as f:
        f.write(json.dumps(rec) + "\n")
    print(dst)


def shrink(src, tmp):
    """A JPEG at most 1100 px tall: a phone screen stays readable, fifteen of them stay a few MB."""
    out = os.path.join(tmp, hashlib.sha1(src.encode()).hexdigest() + ".jpg")
    if shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", "scale=-2:'min(1100,ih)'",
                            "-q:v", "4", out], capture_output=True)
        if r.returncode == 0 and os.path.exists(out):
            return out, "image/jpeg"
    ext = os.path.splitext(src)[1].lower()
    return src, {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext, "image/png")


CSS = """
:root{color-scheme:light dark;--bg:#fff;--fg:#14161a;--dim:#6b7280;--line:#e5e7eb;--ok:#15803d;--bad:#b91c1c}
@media (prefers-color-scheme:dark){:root{--bg:#111318;--fg:#e6e8ec;--dim:#9aa1ad;--line:#2a2f38;--ok:#4ade80;--bad:#f87171}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 -apple-system,system-ui,sans-serif}
header{padding:20px 24px;border-bottom:1px solid var(--line)}
h1{font-size:20px;margin:0 0 6px}
.meta{color:var(--dim);font-size:13px}
.res{display:inline-block;padding:1px 10px;border-radius:99px;font-weight:600;font-size:13px;color:#fff}
.res.ok{background:var(--ok)}.res.bad{background:var(--bad)}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;margin:12px 0 0}
dt{color:var(--dim)}dd{margin:0}
.wrap{overflow-x:auto;padding:16px 24px}
table{border-collapse:collapse}
th,td{border:1px solid var(--line);padding:8px;vertical-align:top;text-align:left}
thead th{position:sticky;top:0;background:var(--bg);font-size:13px}
th.row{min-width:150px;max-width:220px;font-weight:600}
td{width:240px}
figure{margin:0}
img{width:220px;height:auto;display:block;border-radius:6px;cursor:zoom-in;border:3px solid transparent}
figure.fail img{border-color:var(--bad)}
figcaption{font-size:12px;color:var(--dim);margin-top:4px}
figure.fail figcaption{color:var(--bad);font-weight:600}
dialog{padding:0;border:0;background:transparent;max-width:96vw;max-height:96vh}
dialog img{width:auto;max-width:96vw;max-height:94vh;cursor:zoom-out}
dialog::backdrop{background:rgba(0,0,0,.8)}
"""

JS = """
const d=document.querySelector('dialog'),big=d.querySelector('img');
document.querySelectorAll('td img').forEach(i=>i.onclick=()=>{big.src=i.src;d.showModal()});
d.onclick=()=>d.close();
"""


def compose(a):
    p = shots_path(a.dir, a.case)
    if not os.path.exists(p):
        sys.exit(f"no shots for {a.case}: `grid.py add` first")
    shots = [json.loads(l) for l in open(p) if l.strip()]
    for s in shots:
        f = os.path.join(a.dir, s["file"])
        if not os.path.exists(f) or sha256(f) != s["sha256"]:
            sys.exit(f"{s['file']} changed or went missing after `add`")
    failed = [s for s in shots if not s["ok"]]
    if failed and a.result.lower().startswith("pass"):
        sys.exit("failing shot(s) but --result says Pass: " + "; ".join(f"{s['row']} / {s['device']}: {s['note']}"
                                                                         for s in failed))
    rows = list(dict.fromkeys(s["row"] for s in shots))
    # design columns first, so the design sits beside the screens it is compared with
    cols = list(dict.fromkeys(s["device"] for s in sorted(shots, key=lambda s: s["platform"] != "design")))
    plat_of = {s["device"]: s["platform"] for s in shots}
    row_res = dict(x.split("=", 1) for x in a.row_result)
    tmp = tempfile.mkdtemp(prefix="grid-")
    try:
        body = []
        for r in rows:
            cells = []
            for c in cols:
                mine = [s for s in shots if s["row"] == r and s["device"] == c]
                if not mine:
                    cells.append("<td></td>")
                    continue
                figs = []
                for s in mine:
                    f, mime = shrink(os.path.join(a.dir, s["file"]), tmp)
                    data = base64.b64encode(open(f, "rb").read()).decode()
                    cap = E(s["note"]) if s["note"] else ""
                    figs.append(f'<figure class="{"" if s["ok"] else "fail"}"><img alt="{E(r)}, {E(c)}" '
                                f'src="data:{mime};base64,{data}"><figcaption>{cap}</figcaption></figure>')
                cells.append("<td>" + "".join(figs) + "</td>")
            rr = row_res.get(r, "")
            tag = f'<br><span class="res {"ok" if rr.lower().startswith("pass") else "bad"}">{E(rr)}</span>' if rr else ""
            body.append(f'<tr><th class="row" scope="row">{E(r)}{tag}</th>{"".join(cells)}</tr>')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    head = "".join(f'<th scope="col">{E(c)}<br><span class="meta">{E(plat_of[c])}</span></th>' for c in cols)
    ok = a.result.lower().startswith("pass")
    app = [s for s in shots if s["platform"] != "design"]
    # the record also goes inside the page, so verdict.py sees an edit to either; first_shot lets it refuse
    # screenshots taken before the commit (a design column may be older: it is the reference, not the build)
    rec = {"case": a.case, "shows": a.shows, "expected": a.expected, "result": a.result, "build": a.build,
           "note": a.note, "rows": rows, "devices": [c for c in cols if plat_of[c] != "design"],
           "design": [c for c in cols if plat_of[c] == "design"],
           "platforms": sorted({s["platform"] for s in shots if s["platform"] in APP_PLATFORMS}),
           "shots": len(app), "first_shot": min((s["at"] for s in app), default=None), "failed": len(failed)}
    inner = json.dumps(rec).replace("</", "<\\/")
    title = f"{a.case}: {a.shows}"
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title><style>{CSS}</style></head><body>
<header><h1>{E(title)} <span class="res {"ok" if ok else "bad"}">{E(a.result)}</span></h1>
<dl><dt>Expected</dt><dd>{E(a.expected)}</dd><dt>Build</dt><dd>{E(a.build)}</dd>
<dt>Screens</dt><dd>{len(rows)} state(s) &times; {len([c for c in cols if plat_of[c] != "design"])} device(s), {len(shots)} screenshot(s)</dd>
{f"<dt>Note</dt><dd>{E(a.note)}</dd>" if a.note else ""}</dl>
<p class="meta">Click a screenshot to see it full size.</p></header>
<div class="wrap"><table><thead><tr><th>State</th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>
<dialog><img alt=""></dialog><script>{JS}</script>
<script type="application/json" id="grid-record">{inner}</script></body></html>
"""
    out = os.path.join(a.dir, a.case + ".html")
    open(out, "w").write(page)
    rec = {**rec, "page": os.path.basename(out), "sha256": sha256(out), "composed": time.time()}
    json.dump(rec, open(os.path.join(a.dir, a.case + ".json"), "w"), indent=1)
    print(out)
    return 0 if ok else 1


def reset(a):
    """Drop a case's shots, page and record: a new build is shot from scratch, never on top of the old shots."""
    for f in (shots_path(a.dir, a.case), os.path.join(a.dir, a.case + ".html"), os.path.join(a.dir, a.case + ".json")):
        if os.path.exists(f):
            os.remove(f)
    shutil.rmtree(os.path.join(a.dir, a.case), ignore_errors=True)
    print(f"{a.case}: no shots")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add")
    s.add_argument("dir"); s.add_argument("case")
    s.add_argument("--row", required=True, help="the state: market, language, guest or signed in")
    s.add_argument("--device", required=True, help='e.g. "Pixel 360dp, font 1.3" or "iPhone SE"; "Figma" for a design column')
    s.add_argument("--platform", required=True, choices=list(APP_PLATFORMS) + ["design"])
    s.add_argument("--shot", required=True)
    s.add_argument("--note", default="")
    s.add_argument("--fail", action="store_true", help="this screen does not meet Expected")
    s = sub.add_parser("compose")
    s.add_argument("dir"); s.add_argument("case")
    s.add_argument("--shows", required=True); s.add_argument("--expected", required=True)
    s.add_argument("--result", required=True); s.add_argument("--build", required=True)
    s.add_argument("--row-result", action="append", default=[], metavar="ROW=RESULT")
    s.add_argument("--note", default="")
    s = sub.add_parser("reset")
    s.add_argument("dir"); s.add_argument("case")
    a = ap.parse_args()
    if a.cmd in ("add", "reset"):
        (add if a.cmd == "add" else reset)(a)
        return 0
    return compose(a)


if __name__ == "__main__":
    sys.exit(main())
