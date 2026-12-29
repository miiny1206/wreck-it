#!/usr/bin/env python3
"""Compare the texts of the design with the texts on the screenshots, and list the design's screens nobody shot.

  design_check.py <qa.json> [--ticket APP-1]

It decides nothing about who is right. It makes a difference visible: each one is either gone after a fix, or stands in
the ticket comment with its reason. Runs for a ticket whose design file is on this computer:
  tickets[].figma     the link; its node-id is the frame, or the section that holds the frames
  tickets[].design    {"file": "~/Downloads/shop.fig",       or `design_files` in config.json: {"<figma file key>": "<path>"}
                       "node": "31:5448",                     when it is not the node of the link
                       "skip": {"31:5473": "the phone's own dialog"},
                       "differences": [{"text": "New in", "why": "..."}, {"match": "^Pant ", "why": "product names of the shop"}]}

A state (`--row`) of the grid belongs to a frame through `grid.py add --platform design --node <id>`; a ticket with one
frame needs no --node. The app's text is read from the after shots of that state (macOS text recognition, else
tesseract), and from the screen dump given with `grid.py add --text`, never from the code: a test that takes its expected
text from the app's own file agrees with any mistake in it. Not compared: clocks, prices, bare numbers, capitals,
punctuation and accents. Writes design-<ticket>.json next to qa.json; verdict.py and report.py read it.
Exit 1 while a difference has no reason or a screen is not shot. The design is read with OpenPencil's `openpencil`.
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata

HERE = os.path.dirname(os.path.realpath(__file__))
# Texts a person can see: not hidden, not transparent, and inside the frame (a wide picture strip holds the texts of
# the next screens too). The walk adds up x and y because a frame may sit anywhere on the page.
READ = """
const root = await figma.getNodeByIdAsync(%s);
if (!root) return null;
const kinds = ['FRAME', 'INSTANCE'];
const isScreen = n => kinds.includes(n.type) && n.visible !== false;
const frames = kinds.concat('COMPONENT').includes(root.type) ? [root] : (root.children || []).filter(isScreen);
return frames.map(f => {
  const texts = [];
  const walk = (n, x, y, box) => {
    if (n.visible === false || n.opacity === 0) return;
    if (n !== f && n.clipsContent) box = [Math.max(box[0], x), Math.max(box[1], y), Math.min(box[2], x + n.width), Math.min(box[3], y + n.height)];
    if (n.type === 'TEXT' && x < box[2] - 2 && x + n.width > box[0] + 2 && y < box[3] - 2 && y + n.height > box[1] + 2) texts.push(n.characters);
    for (const c of n.children || []) walk(c, x + (c.x || 0), y + (c.y || 0), box);
  };
  walk(f, 0, 0, [0, 0, f.width, f.height]);
  return {id: f.id, name: f.name, texts};
});
"""


def config():
    try:
        return json.load(open(os.path.expanduser("~/.config/wreck-it/config.json")))
    except (OSError, ValueError):
        return {}


def source(t, cfg):
    """(design file, node) of a ticket, or None when there is nothing to compare with."""
    d = t.get("design") if isinstance(t.get("design"), dict) else {}
    link = str(t.get("figma") or "")
    key = re.search(r"figma\.com/(?:design|file|proto)/(\w+)", link)
    node = re.search(r"node-id=(\d+)[-:](\d+)", link.replace("%3A", ":"))
    path = d.get("file") or (key and (cfg.get("design_files") or {}).get(key.group(1)))
    node = d.get("node") or (node and f"{node.group(1)}:{node.group(2)}")
    return (os.path.expanduser(path), node) if path and node else None


def shots(qa, t):
    """[{node, row, device, path, text}] : the after shots of each state that has a design picture beside it."""
    out, one = [], len(qa.get("tickets", [])) == 1
    for c in qa.get("cases", []):
        if not c.get("grid") or not (one or c.get("ticket") == t["id"]):
            continue
        p = c["grid"] if os.path.isabs(c["grid"]) else os.path.join(os.path.dirname(qa["_path"]), c["grid"])
        try:
            pics = json.load(open(p)).get("pictures") or []
        except (OSError, ValueError):
            continue
        for d in [x for x in pics if x["side"] == "design"]:
            out += [{"node": d.get("node") or "", "row": x["row"], "device": x["device"], "path": os.path.join(os.path.dirname(p), x["file"]),
                     "text": x.get("text") and os.path.join(os.path.dirname(p), x["text"]), "case": c["id"]}
                    for x in pics if x["side"] == "after" and x["row"] == d["row"]]
    return out


def sha(p):
    try:
        return hashlib.sha256(open(p, "rb").read()).hexdigest()
    except OSError:
        return ""


def record_path(qa, t):
    return os.path.join(os.path.dirname(qa["_path"]), f"design-{t['id']}.json")


def reason(t, text):
    """The reason given for a difference, and whether it covers a whole kind of text (`match`)."""
    d = t.get("design") if isinstance(t.get("design"), dict) else {}
    for x in d.get("differences") or []:
        why = str(x.get("why") or "").strip()
        if why and x.get("text") is not None and words(x["text"]) == words(text):
            return why, None
        if why and x.get("match") and re.search(x["match"], text):
            return why, x["match"]
    return None, None


def skipped(t):
    d = t.get("design") if isinstance(t.get("design"), dict) else {}
    return {k: v for k, v in (d.get("skip") or {}).items() if str(v or "").strip()}


def problems(qa, t, cfg=None):
    """What is still silent, for the gate; [] when the ticket has no design file."""
    src = source(t, config() if cfg is None else cfg)
    if not src:
        return []
    run = f"`design_check.py {os.path.basename(qa['_path'])} --ticket {t['id']}`"
    try:
        rec = json.load(open(record_path(qa, t)))
    except (OSError, ValueError):
        return [f"{t['id']}: the design was not compared with the screens: {run}"]
    if rec.get("node") != src[1] or rec.get("shots") != {x["path"]: sha(x["path"]) for x in shots(qa, t)}:
        return [f"{t['id']}: the screens changed since the design was compared: {run} again"]
    out = []
    for s in [s for s in rec["screens"] if not s["shot"] and s["id"] not in skipped(t)]:
        name = s["id"] + (f", \"{s['first']}\"" if s["first"] else "")
        out.append(f"{t['id']}: the design's screen '{s['name']}' ({name}) is not shot: add it to a grid, or say why in design.skip")
    return out + [f"{t['id']}: the design says \"{x['text']}\", {x['device']} shows \"{x['app'] or 'nothing like it'}\" ({x['row']}): "
                  f"fix it, or give the reason in design.differences" for x in rec["differences"] if not reason(t, x["text"])[0]]


# ---------------------------------------------------------------- comparing
def words(s):
    """Words without capitals, accents, punctuation and pictures; letters a reader of pictures mixes up are one."""
    s = unicodedata.normalize("NFKD", str(s)).casefold()
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"['’‘`´]", "", s)
    return [w.translate(str.maketrans({"i": "l", "ı": "l", "1": "l", "|": "l", "0": "o"})) for w in re.findall(r"[^\W_]+", s)]


def compared(s):
    """A clock, a price, a bare number or a picture is no text to compare."""
    return bool(re.search(r"[^\W\d_]{2,}", re.sub(r"(?i)\b(eur|usd|gbp|chf)\b", "", s)))


def holds(lines, text):
    """The words of the text follow each other on the screen, also when other text stands between its lines."""
    want = words(text)
    rows = [words(l) for l in lines]
    flat = [w for r in rows for w in r]
    if any(flat[i:i + len(want)] == want for i in range(len(flat) - len(want) + 1)):
        return True
    i = 0
    for r in rows:  # wrapped text: whole lines, in order
        if r and want[i:i + len(r)] == r:
            i += len(r)
    return i == len(want)


def nearest(lines, text):
    best = max(lines, key=lambda l: difflib.SequenceMatcher(None, " ".join(words(l)), " ".join(words(text))).ratio(), default="")
    return best if best and difflib.SequenceMatcher(None, " ".join(words(best)), " ".join(words(text))).ratio() >= 0.5 else ""


def read_design(path, node):
    if not shutil.which("openpencil"):
        sys.exit("openpencil is not installed: `bun add -g @open-pencil/cli`")
    if not os.path.isfile(path):
        sys.exit(f"no design file at {path}")
    r = subprocess.run(["openpencil", "eval", path, "--code", READ % json.dumps(node)], capture_output=True, text=True, timeout=180)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        sys.exit(f"openpencil could not read {path}: {(r.stderr or r.stdout)[-400:]}")
    if not got:
        sys.exit(f"node {node} is not in {path}, or holds no screen: is the file older than the link?")
    return got


def read_pictures(paths):
    """{path: [lines]}"""
    if not paths:
        return {}
    if sys.platform == "darwin" and os.path.exists("/usr/bin/swift"):  # not the PATH's: a version manager may stand there
        r = subprocess.run(["/usr/bin/swift", os.path.join(HERE, "ocr.swift"), *paths], capture_output=True, text=True, timeout=300)
        try:
            return json.loads(r.stdout)
        except ValueError:
            sys.exit(f"could not read the text on the screenshots: {(r.stderr or r.stdout)[-400:]}")
    if shutil.which("tesseract"):
        return {p: [l for l in subprocess.run(["tesseract", p, "-"], capture_output=True, text=True).stdout.splitlines() if l.strip()]
                for p in paths}
    sys.exit("nothing here reads text on a picture (macOS or tesseract): give each shot its screen dump with `grid.py add --text`")


def check(qa, t, src):
    path, node = src
    frames = read_design(path, node)
    here = shots(qa, t)
    for x in here:
        x["node"] = x["node"] or (frames[0]["id"] if len(frames) == 1 else "")
    lone = [x for x in here if not x["node"]]
    if lone:
        sys.exit(f"{lone[0]['case']} '{lone[0]['row']}': say which frame its design picture is, `grid.py add --node <id>`: "
                 + ", ".join(f"{f['id']} {f['name']} \"{(f['texts'] or [''])[0][:30]}\"" for f in frames))
    ids = {f["id"] for f in frames}
    need = [x["path"] for x in here if x["node"] in ids and not x["text"]]
    seen = read_pictures(sorted(set(need)))
    screens, diffs = [], []
    for f in frames:
        texts = list(dict.fromkeys(s.strip() for s in f["texts"] if compared(s)))
        mine = [x for x in here if x["node"] == f["id"]]
        bad = set()
        for row, dev in dict.fromkeys((x["row"], x["device"]) for x in mine):
            lines = []
            for x in [x for x in mine if (x["row"], x["device"]) == (row, dev)]:
                lines += open(x["text"], errors="ignore").read().splitlines() if x["text"] else seen.get(x["path"], [])
            for s in [s for s in texts if not holds(lines, s)]:
                bad.add(s)
                diffs.append({"screen": f["id"], "row": row, "device": dev, "text": " ".join(s.split()), "app": nearest(lines, s)})
        screens.append({"id": f["id"], "name": f["name"], "first": " ".join((texts or [""])[0].split())[:40], "shot": bool(mine),
                        "texts": len(texts), "same": len(texts) - len(bad) if mine else 0})
    rec = {"ticket": t["id"], "node": node, "file": os.path.basename(path), "at": time.strftime("%FT%TZ", time.gmtime()),
           "screens": screens, "differences": diffs, "shots": {x["path"]: sha(x["path"]) for x in here}}
    json.dump(rec, open(record_path(qa, t), "w"), indent=1, ensure_ascii=False)
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("qa")
    ap.add_argument("--ticket")
    a = ap.parse_args()
    qa = json.load(open(a.qa))
    qa["_path"] = os.path.abspath(a.qa)
    cfg, left, ran = config(), [], 0
    for t in [t for t in qa.get("tickets", []) if a.ticket in (None, t["id"])]:
        src = source(t, cfg)
        if not src:
            print(f"{t['id']}: no design file to compare with")
            continue
        rec, ran = check(qa, t, src), ran + 1
        shot = [s for s in rec["screens"] if s["shot"]]
        print(f"{t['id']}: {len(shot)} of {len(rec['screens'])} screens shot, {sum(s['same'] for s in shot)} of "
              f"{sum(s['texts'] for s in shot)} texts the same")
        left += problems(qa, t, cfg)
    print("\n".join(f"- {x}" for x in left) or ("nothing left to explain" if ran else ""))
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
