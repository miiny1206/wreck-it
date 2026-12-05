#!/usr/bin/env python3
"""Check what QA installs is the build that was filmed, without filming it again.

The clips are made on a local release build of the commit. After the publish, this reads the shipped
artifact and exits 1 when it differs in what matters. It exists because an OTA once shipped with an
empty `extra` (the env file was not loaded) and crashed at start, while the local build was fine.

  artifact_check.py ota --url <manifest url> --runtime 6.2.8 --platform ios [--channel staging]
  artifact_check.py binary <file.ipa | App.app | file.apk> [--version 6.2.8] [--build 26] [--bundle id]

Prints one JSON line (the update id or the version/build/bundle read) for build.ref in qa.json.
"""
import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile


def ota(a):
    h = {"expo-runtime-version": a.runtime, "expo-platform": a.platform, "expo-protocol-version": "1",
         "accept": "multipart/mixed,application/expo+json,application/json",
         "user-agent": "wreck-it-artifact-check/1 curl/8"}
    if a.channel:
        h["expo-channel-name"] = a.channel
    with urllib.request.urlopen(urllib.request.Request(a.url, headers=h), timeout=30) as r:
        body, ctype = r.read().decode("utf-8", "replace"), r.headers.get("content-type", "")
        if r.status == 204 or not body.strip():
            return {"kind": "ota", "id": None}, ["no update published for this runtime and channel (HTTP 204)"]
    if "multipart" in ctype:
        # Only the manifest part: the parts after it (extensions, directive)
        # are JSON too, so a greedy match across them is not one document.
        b = re.search(r"boundary=\"?([^\";]+)", ctype)
        part = body.split('name="manifest"', 1)[-1]
        if b:
            part = part.split("--" + b.group(1), 1)[0]
        m = re.search(r"\{.*\}", part, re.S)
        body = m.group(0) if m else "{}"
    man = json.loads(body)
    extra = (man.get("extra") or {}).get("expoClient", {}).get("extra") or {}
    errs = []
    if man.get("runtimeVersion") != a.runtime:
        errs.append(f"runtimeVersion {man.get('runtimeVersion')!r}, expected {a.runtime!r}")
    if not extra:
        errs.append("extra.expoClient.extra is empty: the bundle was published without its env")
    for k in a.extra_key:
        if not extra.get(k):
            errs.append(f"extra.{k} missing or empty")
    return {"kind": "ota", "id": man.get("id"), "createdAt": man.get("createdAt"),
            "runtime": man.get("runtimeVersion"), "extra_keys": len(extra)}, errs


def binary(a):
    p, tmp = a.file, None
    try:
        if p.endswith(".apk"):
            aapt = shutil.which("aapt") or next(iter(sorted(
                __import__("glob").glob(os.path.expanduser("~/Library/Android/sdk/build-tools/*/aapt")), reverse=True)), None)
            if not aapt:
                sys.exit("aapt not found (Android build-tools)")
            out = subprocess.run([aapt, "dump", "badging", p], capture_output=True, text=True).stdout
            m = re.search(r"package: name='([^']+)' versionCode='([^']+)' versionName='([^']+)'", out)
            info = {"kind": "apk", "bundle": m.group(1), "build": m.group(2), "version": m.group(3)} if m else {}
        else:
            if p.endswith(".ipa"):
                tmp = tempfile.mkdtemp()
                with zipfile.ZipFile(p) as z:
                    name = next(n for n in z.namelist() if re.match(r"Payload/[^/]+\.app/Info\.plist$", n))
                    z.extract(name, tmp)
                    plist = os.path.join(tmp, name)
            else:
                plist = os.path.join(p, "Info.plist")
            d = plistlib.load(open(plist, "rb"))
            info = {"kind": "ios", "bundle": d.get("CFBundleIdentifier"), "version": d.get("CFBundleShortVersionString"),
                    "build": d.get("CFBundleVersion"), "updates_url": d.get("EXUpdatesURL")}
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    errs = [f"{k} {info.get(k)!r}, expected {v!r}" for k, v in
            (("version", a.version), ("build", a.build), ("bundle", a.bundle)) if v and str(info.get(k)) != str(v)]
    if not info:
        errs.append("could not read the version from the artifact")
    return info, errs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    o = sp.add_parser("ota")
    o.add_argument("--url", required=True)
    o.add_argument("--runtime", required=True)
    o.add_argument("--platform", choices=["ios", "android"], required=True)
    o.add_argument("--channel")
    o.add_argument("--extra-key", action="append", default=[], help="a key that must be non-empty in extra")
    b = sp.add_parser("binary")
    b.add_argument("file")
    b.add_argument("--version")
    b.add_argument("--build")
    b.add_argument("--bundle")
    a = ap.parse_args()
    info, errs = ota(a) if a.cmd == "ota" else binary(a)
    print(json.dumps(info))
    for e in errs:
        print("MISMATCH:", e, file=sys.stderr)
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
