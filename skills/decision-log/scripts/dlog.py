#!/usr/bin/env python3
"""Decision log: one TSV row per decision (ts, phase, decision, why, evidence, result).

  dlog.py add <log.tsv> <phase> <decision> <why> <evidence> <result>
  dlog.py check <log.tsv> [--repo DIR]   every evidence pointer must resolve (path exists, commit exists, URL/ticket form)
  dlog.py show <log.tsv> [--last N]

Append-only: fix a wrong row with a new row whose decision starts "supersedes <ts>" (or
"<ts>#n" for the n-th row with that ts); check skips superseded rows. Cells are made single-line; a cell starting with = + - @ gets a leading quote.
"""
import argparse, datetime as dt, os, re, subprocess, sys

HEAD = ["ts", "phase", "decision", "why", "evidence", "result"]


def cell(s):
    s = re.sub(r"[\t\r\n]+", " ", str(s)).strip()
    return "'" + s if s[:1] in "=+-@" else s


def add(a):
    new = not os.path.exists(a.log) or os.path.getsize(a.log) == 0
    os.makedirs(os.path.dirname(os.path.abspath(a.log)), exist_ok=True)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(a.log, "a") as f:
        if new:
            f.write("\t".join(HEAD) + "\n")
        f.write("\t".join(cell(x) for x in [ts, a.phase, a.decision, a.why, a.evidence, a.result]) + "\n")


def rows(path):
    lines = open(path).read().splitlines()
    return [dict(zip(HEAD, l.split("\t"))) for l in lines[1:] if l.strip()]


def resolves(tok, repo):
    t = tok.strip().strip("`'\"").rstrip(".,;")
    if not t:
        return None
    if re.match(r"https?://", t) or re.match(r"^(#|!|[A-Z]+-)\d+$", t) or re.match(r"^(MR|PR)\s*!?#?\d+$", t, re.I):
        return True  # links and ticket/MR ids are checked by the reviewer, not here
    if re.fullmatch(r"[0-9a-f]{7,40}", t):
        return subprocess.run(["git", "-C", repo, "cat-file", "-e", t + "^{commit}"], capture_output=True).returncode == 0
    p = os.path.expanduser(re.sub(r":\d+(-\d+)?$", "", t))
    if "/" in p or re.search(r"\.\w{1,5}$", p):
        return os.path.exists(p if os.path.isabs(p) else os.path.join(repo, p))
    return None  # prose, not a pointer


def check(a):
    bad = 0
    rs = rows(a.log)
    gone = {t for r in rs for t in re.findall(r"supersedes (\d{4}-\d\d-\d\dT[\d:]+Z(?:#\d+)?)", r.get("decision", ""))}
    seen = {}
    for i, r in enumerate(rs, 2):
        seen[r["ts"]] = seen.get(r["ts"], 0) + 1
        if r["ts"] in gone or f"{r['ts']}#{seen[r['ts']]}" in gone:
            continue
        ev = r.get("evidence", "")
        toks = [t for t in re.split(r"[,\s]+(?=\S)", ev.replace("commit ", "")) if t]
        verdicts = [(t, resolves(t, a.repo)) for t in toks]
        pointers = [v for v in verdicts if v[1] is not None]
        if r.get("phase") == "start":
            continue
        if not pointers:
            print(f"line {i}: no evidence pointer: {r.get('decision','')[:70]!r} -> {ev!r}"); bad += 1
        for t, ok in pointers:
            if not ok:
                print(f"line {i}: evidence does not resolve: {t}"); bad += 1
    print("OK" if not bad else f"{bad} problem(s)")
    sys.exit(1 if bad else 0)


def show(a):
    rs = rows(a.log)[-a.last:] if a.last else rows(a.log)
    for r in rs:
        print(" | ".join(r.get(h, "") for h in HEAD))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add"); p.add_argument("log")
    for h in HEAD[1:]:
        p.add_argument(h)
    c = sub.add_parser("check"); c.add_argument("log"); c.add_argument("--repo", default=os.getcwd())
    s = sub.add_parser("show"); s.add_argument("log"); s.add_argument("--last", type=int, default=0)
    a = ap.parse_args()
    {"add": add, "check": check, "show": show}[a.cmd](a)


if __name__ == "__main__":
    main()
