#!/usr/bin/env python3
"""Can this setup run every case? Asked once before shooting, so a missing order, coupon or push is known in the
first minute and not after an hour of filming.

  doctor.py <qa.json> [--write]

A case names what it depends on: `"needs": ["real order", "staging account"]`. ~/.config/wreck-it/config.json says
how each one is answered, and qa.json `needs` can add or override for one run:
  "needs": {"staging account": {"cmd": "./check-login.sh"},      exit 0 = it is there
            "real order": "hand: the store has no test payment",  a person does it, always
            "android phone": "yes"}

It also checks that the proof stands at build.commit and that the build is named. --write moves each case only a
person can do to qa.hand_tests, with the reason. Exit 0: everything left can run.
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import verdict as V  # noqa: E402


def answer(spec, cwd):
    """(state, why) of one need: ok, hand, no, or unknown."""
    if isinstance(spec, dict) and spec.get("cmd"):
        try:
            r = subprocess.run(spec["cmd"], shell=True, cwd=cwd, capture_output=True, text=True,
                               timeout=float(spec.get("timeout", 60)))
        except subprocess.TimeoutExpired:
            return "no", f"`{spec['cmd']}` did not answer"
        last = (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]
        return ("ok", "") if r.returncode == 0 else ("no", last[0][:160] or f"`{spec['cmd']}` exited {r.returncode}")
    s = str(spec or "").strip()
    if s.lower().startswith("hand:") and s[5:].strip():
        return "hand", s[5:].strip()
    if s.lower() in ("yes", "ok"):
        return "ok", ""
    return "unknown", "say how to check it: `needs` in config.json or qa.json"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("qa")
    ap.add_argument("--write", action="store_true", help="move the cases only a person can do to qa.hand_tests")
    a = ap.parse_args()
    qa = V.load_qa(a.qa)
    specs = {**(V.config().get("needs") or {}), **(qa.get("needs") or {})}
    bad = []

    def say(ok, what, why=""):
        print(("ok    " if ok else "NO    ") + what + (f": {why}" if why else ""))
        if not ok:
            bad.append(what)

    b = qa.get("build") or {}
    gap = V.proof_gap(qa) if (qa.get("proof") or {}).get("command") else None
    print(f"later proof at build.commit: {gap}" if gap else "ok    proof at build.commit")  # doctor may run before prove
    if b.get("channel") != "local":
        say(bool(b.get("ref")), "build", V.ota_refs(b) and ", ".join(V.ota_refs(b).values()) or "build.ref is empty")
    cases = [c for c in qa.get("cases", []) if c.get("kind") != "Machine"]
    asked = list(dict.fromkeys(n for c in cases for n in c.get("needs") or []))
    got = {n: answer(specs.get(n), os.path.dirname(qa["_path"])) for n in asked}
    for n, (st, why) in got.items():
        if st == "hand":
            print(f"hand  {n}: {why}")
        else:
            say(st == "ok", n, why)
    hand = [(c, n) for c in cases for n in (c.get("needs") or []) if got[n][0] == "hand"]
    hand = list({c["id"]: (c, n) for c, n in reversed(hand)}.values())[::-1]
    stuck = [c["id"] for c in cases if any(got[n][0] in ("no", "unknown") for n in c.get("needs") or [])]
    print(f"{len(cases) - len(hand) - len([i for i in stuck if i not in {c['id'] for c, _ in hand}])} case(s) can run"
          + (f"; by hand: {' '.join(c['id'] for c, _ in hand)}" if hand else "")
          + (f"; blocked: {' '.join(stuck)}" if stuck else ""))
    if a.write:
        raw = json.load(open(a.qa))
        ids = {c["id"]: n for c, n in hand}
        tests = raw.setdefault("qa", {}).setdefault("hand_tests", [])
        for c in [c for c in raw["cases"] if c.get("id") in ids]:
            n = ids[c["id"]]
            tests.append({"id": c["id"], "kind": c.get("kind"), "ticket": c.get("ticket"), "device": c.get("device", ""),
                          "steps": c.get("qa_text") or c.get("shows", ""), "expected": c.get("expected", ""),
                          "need": n, "why": got[n][1]})
        raw["cases"] = [c for c in raw["cases"] if c.get("id") not in ids]
        one = len(raw.get("tickets", [])) == 1
        for t in raw.get("tickets", []):  # nothing left to show on a device: the ticket says who shows it
            gone = [i for i in ids if one or next(h for h in tests if h["id"] == i).get("ticket") == t["id"]]
            if gone and not t.get("platform_note") and not any(
                    c for c in raw["cases"] if c.get("kind") not in ("Machine", "Smoke") and (one or c.get("ticket") == t["id"])):
                t["platform_note"] = f"by hand ({', '.join(gone)}): {got[ids[gone[0]]][1]}"
        raw["doctor"] = {"at": time.strftime("%FT%TZ", time.gmtime()), "by_hand": list(ids), "blocked": stuck}
        json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)
        print(f"written to {a.qa}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
