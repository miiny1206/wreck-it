#!/usr/bin/env python3
"""Was the local build made with the env QA's build gets? Compare the two env sources key by key.

build_compare.py reads artifacts, but a value the bundler compiles into code (a `true` feature flag, a
number) leaves no host or token to find. One such flag (off locally, on in CI's vault) made two rounds
of clips worthless. Run this before the first clip: the env the local build used against the env CI uses.

  env_compare.py <local> <ci> [--ignore REGEX] [--json]

Each side is a dotenv file, or `cmd:<shell command>` that prints KEY=VALUE lines (CI's vault pull, `env`
after sourcing the build script). Values are never printed: a difference shows as two 8-char hashes.
Keys matching --ignore (build number, runtime, signing) are skipped. Exit 0 and prints SAME when every
other key matches; exit 1 with the keys otherwise. Put the printed line in build.same_as.env_compare.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys

LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def parse(text):
    out = {}
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        m = LINE.match(line)
        if not m:
            continue
        v = m.group(2).strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        else:
            v = re.sub(r"\s+#.*$", "", v)
        out[m.group(1)] = v
    return out


def load(src):
    if src.startswith("cmd:"):
        r = subprocess.run(src[4:], shell=True, capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"{src[4:]} exited {r.returncode}: {r.stderr.strip()[-500:]}")
        out = parse(r.stdout)
    else:
        out = parse(open(src).read())
    if not out:
        sys.exit(f"{src}: no KEY=VALUE line, so nothing was compared (a locked vault or a pull that failed?)")
    return out


def h(v):
    return hashlib.sha256(v.encode()).hexdigest()[:8]


def compare(a, b, ignore=None):
    skip = re.compile(ignore) if ignore else None
    keys = sorted(k for k in set(a) | set(b) if not (skip and skip.search(k)))
    diff = []
    for k in keys:
        if k not in a:
            diff.append({"key": k, "local": None, "ci": h(b[k])})
        elif k not in b:
            diff.append({"key": k, "local": h(a[k]), "ci": None})
        elif a[k] != b[k]:
            diff.append({"key": k, "local": h(a[k]), "ci": h(b[k])})
    return keys, diff


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("local")
    ap.add_argument("ci")
    ap.add_argument("--ignore", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    keys, diff = compare(load(a.local), load(a.ci), a.ignore or None)
    if a.json:
        print(json.dumps({"keys": len(keys), "differ": diff}))
    elif not diff:
        print(f"SAME ({len(keys)} keys)")
    else:
        print(f"DIFFERENT: {len(diff)} of {len(keys)} keys")
        for d in diff:
            print(f"- {d['key']}: local {d['local'] or 'missing'}, ci {d['ci'] or 'missing'}")
    sys.exit(1 if diff else 0)


if __name__ == "__main__":
    main()
