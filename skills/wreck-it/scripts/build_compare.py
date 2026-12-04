#!/usr/bin/env python3
"""Is the local build the build QA gets? Compare the two artifacts, not their recipes.

A local release build counts for Ready only when it matches what QA installs. Saying so in qa.json
is not enough: a local build once lacked a whole SDK because its env file missed the variables the
CI vault adds, and every clip made on it was worthless. This reads both artifacts and exits 1 on a
difference that changes behaviour.

  build_compare.py <qa artifact> <local artifact> [--ignore-host regex] [--json]

Artifacts: .apk, .aab, .ipa or an .app directory (same platform on both sides).
Compared:
- native code: Android dex packages (3 levels deep) / iOS frameworks and app extensions;
- app.config `extra` (expo) when present;
- hosts and long tokens in the JS bundle: an env value that differs shows up here
  (a missing SDK key, another project token, a different API base URL).
"""
import argparse
import json
import os
import plistlib
import re
import sys
import zipfile

# Hermes packs strings without separators, so a host ends at the first known TLD.
HOST = re.compile(rb"https?://((?:[a-z0-9-]+\.)+?(?:com|io|dev|net|org|app|cloud|online|link|eu|nl|co))", re.I)
TOKEN = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
DEX_CLASS = re.compile(rb"L([a-z][a-z0-9_]*/[a-z][a-z0-9_]*/[a-z][a-z0-9_]*)/[A-Za-z0-9_$/]+;")


class Art:
    def __init__(self, path):
        self.path = path
        self.dir = os.path.isdir(path)
        self.zip = None if self.dir else zipfile.ZipFile(path)

    def names(self):
        if self.dir:
            for root, _, files in os.walk(self.path):
                for f in files:
                    yield os.path.relpath(os.path.join(root, f), self.path)
        else:
            yield from self.zip.namelist()

    def read(self, name):
        if self.dir:
            return open(os.path.join(self.path, name), "rb").read()
        return self.zip.read(name)


def summarize(path):
    a = Art(path)
    names = list(a.names())
    out = {"native": set(), "extra": {}, "hosts": set(), "tokens": set()}
    bundle = None
    for n in names:
        base = os.path.basename(n)
        if re.search(r"(^|/)classes\d*\.dex$", n):
            out["native"].update(m.decode() for m in DEX_CLASS.findall(a.read(n)))
        m = re.search(r"([^/]+\.(framework|appex))/", n)
        if m:
            out["native"].add(m.group(1))
        if base == "app.config":
            try:
                out["extra"] = json.loads(a.read(n)).get("extra", {})
            except Exception:
                pass
        if base in ("index.android.bundle", "main.jsbundle"):
            bundle = n
    if bundle:
        data = a.read(bundle)
        out["hosts"] = {h.decode().lower() for h in HOST.findall(data)}
        out["tokens"] = {t.decode() for t in TOKEN.findall(data)}
    return out


def flat(d, p=""):
    r = {}
    for k, v in (d or {}).items():
        if isinstance(v, dict):
            r.update(flat(v, p + k + "."))
        else:
            r[p + k] = json.dumps(v, sort_keys=True)
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("qa")
    ap.add_argument("local")
    ap.add_argument("--ignore-host", default=r"(^|\.)(w3\.org|reactjs\.org|github\.com|apple\.com|example\.com)$")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    q, l = summarize(a.qa), summarize(a.local)
    ign = re.compile(a.ignore_host)
    diff = {
        "native only in QA": sorted(q["native"] - l["native"]),
        "native only in local": sorted(l["native"] - q["native"]),
        "hosts only in QA": sorted(h for h in q["hosts"] - l["hosts"] if not ign.search(h)),
        "hosts only in local": sorted(h for h in l["hosts"] - q["hosts"] if not ign.search(h)),
        "tokens only in QA": sorted(q["tokens"] - l["tokens"]),
        "tokens only in local": sorted(l["tokens"] - q["tokens"]),
    }
    fq, fl = flat(q["extra"]), flat(l["extra"])
    diff["app.config extra differs"] = sorted(k for k in set(fq) | set(fl) if fq.get(k) != fl.get(k))
    bad = {k: v for k, v in diff.items() if v}
    if a.json:
        print(json.dumps(bad, indent=1))
    else:
        for k, v in bad.items():
            print(f"{k} ({len(v)}):")
            for x in v[:25]:
                print("  ", x if "token" not in k else x[:8] + "…")
        print("SAME" if not bad else "DIFFERENT: the local build is not the build QA gets")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
