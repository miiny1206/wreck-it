#!/usr/bin/env python3
"""Where the time went: what the gate refused, how many rounds a run took, how long the proofs ran.

  reflect.py [--run <text in the session path>] [--days 30]

Read it at the end of a batch. A reason that keeps coming back is a missing check in a script, not a missing
sentence in a skill: fix the script, then delete the sentence.
"""
import argparse
import collections
import datetime as D
import glob
import json
import os
import re

VERDICTS = os.environ.get("WRECKIT_VERDICTS", os.path.expanduser("~/.claude/verdicts"))
SESSIONS = os.environ.get("WRECKIT_SESSIONS", os.path.expanduser("~/.claude/test-sessions"))
KINDS = [
    ("evidence names another build", r"--build|does not name"),
    ("evidence shot too early", r"before `verdict.py prove`|older than|taken before"),
    ("no evidence", r"no evidence|not filmed|nothing shown|is empty|does not exist|no film.py"),
    ("case list too long or unlinked", r"at most|film_reason|from_proof|without caller|covered_by"),
    ("result is not a pass", r": result '"),
    ("changes and risks", r"^changes|^risk|in changes covers"),
    ("proof", r"^proof|repro|technique|mutation|exited"),
    ("build details", r"^build\.|same_as|fingerprint|ota_first"),
    ("level and checklist", r"level|checklist|figma"),
    ("handoff text", r"side defect|question|hand test|headline|dependency|English|not fixed|qa\.|tickets\[\]|not_checked"),
]


def kind(issue):
    return next((n for n, r in KINDS if re.search(r, issue)), "other")


def flat(e, out):
    if isinstance(e, dict):
        if e.get("verdict"):
            out.append(e)
        for k in ("history", "records"):
            for x in e.get(k) or []:
                flat(x, out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="", help="only sessions whose path holds this text")
    ap.add_argument("--days", type=float, default=30)
    a = ap.parse_args()
    since = (D.datetime.now(D.timezone.utc) - D.timedelta(days=a.days)).strftime("%FT%TZ")
    recs = {}
    for f in glob.glob(os.path.join(VERDICTS, "*.json")):
        if f.endswith(".pending.json"):
            continue
        got = []
        try:
            flat(json.load(open(f)), got)
        except (OSError, ValueError):
            continue
        for e in got:
            if e.get("qa") and a.run in e["qa"] and str(e.get("at", "")) >= since:
                recs[(e["qa"], e["at"], e.get("stage"), e["verdict"])] = e
    runs = collections.defaultdict(list)
    for k in sorted(recs, key=lambda k: k[1]):
        runs[k[0]].append(recs[k])
    if not runs:
        print("no gate records")
        return
    lines, hit = collections.Counter(), collections.Counter()
    for e in recs.values():
        ks = [kind(str(i)) for i in e.get("issues") or []]
        lines.update(ks)
        hit.update(set(ks))
    first = [next((i for i, e in enumerate(es, 1) if e["verdict"] == "PASS"), None) for es in runs.values()]
    print(f"{len(runs)} run(s), {len(recs)} gate record(s). First pass on try 1: {first.count(1)}, later: "
          f"{sum(1 for x in first if x and x > 1)}, never: {first.count(None)}")
    print("\nWhat the gate refused\n| Reason | Lines | Records |\n|---|---|---|")
    for n, c in lines.most_common():
        print(f"| {n} | {c} | {hit[n]} |")
    print("\nMost rounds\n| Run | Rounds | First pass | Proof runs | Proof minutes |\n|---|---|---|---|---|")
    top = sorted(zip(runs.items(), first), key=lambda x: -len(x[0][1]))[:10]
    for (qa, es), fp in top:
        secs = []
        for p in glob.glob(os.path.join(glob.escape(os.path.dirname(qa)), "**", "proof*.log"), recursive=True):
            m = re.search(r"^seconds=(\d+)", open(p, errors="ignore").read(4000), re.M)
            secs += [int(m.group(1))] if m else []
        name = os.path.relpath(qa, SESSIONS) if qa.startswith(SESSIONS) else qa
        print(f"| {name} | {len(es)} | {fp or 'never'} | {len(secs)} | {sum(secs) / 60:.0f} |")


if __name__ == "__main__":
    main()
