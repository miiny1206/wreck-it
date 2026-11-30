#!/usr/bin/env python3
"""Verdicts for the verify gate, one JSON file per commit in ~/.claude/verdicts/<sha>.json.

  verdict.py write <sha> <PASS|ISSUES|BLOCKED> --verifier <who> --evidence <path> [--evidence ...] [--note "..."]
                [--carries <prior sha>]   delta re-verify: builds on the prior commit's live verdict
  verdict.py waive <sha> --quote "<the user's exact words allowing it>"
  verdict.py release <sha> <PASS|ISSUES|BLOCKED> --verifier <who> --release release.md --risk risk.md
                R3b: the short table on the shipped OTA / binary / deploy; needs the local PASS first
  verdict.py channel <base> <sha>   suggest the R3b channel (ota / binary / web / service / none) from the diff
  verdict.py check <sha> [--for merge|resolve] [--ticket ABC-12]   exit 0 when the local (merge) or release (resolve)
                PASS exists (and, for a batch verdict, lists the ticket)
  write / release take --tickets ABC-12:bug,ABC-30:task for a release batch: tc.md gets a Ticket column ('*' = shared row);
                each ticket needs its own Repro (bug) / Port (port), the shared rows count for all. write --scenarios S1,S2
                (from wreck-it scenarios.py pick) needs a row per scenario. Tickets can be gated one at a time at the
                same head: each write lists the tickets ready so far; check --ticket finds the PASS that lists it.
  verdict.py show <sha>

A PASS needs at least one evidence path that exists (wire log, video, trace, test output) and a verifier
whose own transcript exists and mentions the commit, plus a code review of that commit by another fresh agent (code_review.py,
re-checked against the reviewer's own transcript) that read every changed file and has no open critical/high
finding (--code-review, --dismiss). A carried verdict (--carries) needs a prior PASS or ISSUES
with evidence, at an ancestor commit, and a delta of at most MAX_DELTA changed lines. A waiver needs a quote found in a message the user typed.
Files are append-only history: a new verdict for the same sha keeps the old ones under "history".
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import code_review  # noqa: E402

DIR = os.path.expanduser("~/.claude/verdicts")
# Your own labels (another language, your tracker's words), mapped onto the English ones this script checks.
# ~/.config/wreck-it/labels.json or $WRECKIT_LABELS: {"aliases": {"<your label>": "<English label>"},
# "none_words": ["<your word for none>"], "base_phrases": "<regex added to BASE_NA>"}. See labels.example.json.
_LP = os.path.expanduser(os.environ.get("WRECKIT_LABELS") or "~/.config/wreck-it/labels.json")
LABELS = json.load(open(_LP)) if os.path.exists(_LP) else {}
ALIASES = sorted(((k.lower(), v) for k, v in (LABELS.get("aliases") or {}).items()), key=lambda kv: -len(kv[0]))
NONE = "|".join(["none", "no", "nothing"] + [re.escape(w) for w in LABELS.get("none_words") or []])


def canon(text):
    """A cell or label in your words -> the English label it maps to (prefix match), lower-cased."""
    t = text.strip().strip("*_ ").lower()
    for k, v in ALIASES:
        if t.startswith(k):
            return (v + t[len(k):]).lower()
    return t


# Rows parked as "already on base" were inside what QA expected (every error closes the sheet), so QA
# reopened the ticket. A base defect inside the ticket's expected rule is a Fail at this SHA.
BASE_NA = re.compile((os.environ.get("WRECKIT_BASE_PHRASES") or
                      r"pre-?exist|(on|in) (the )?base|base (also|too|same|as well)\b|already (on|in) (the )?base|"
                      r"not caused by (this|the)") + ("|" + LABELS["base_phrases"] if LABELS.get("base_phrases") else ""), re.I)
GAP = re.compile(r"not (exercised|driven|tested|run|covered|verified)|untested|design limit|"
                 r"still (freez|crash|fail|break|hang)|\bmock(ed)?\b|\b\d+ fail(ed|s)?\b|red check|"
                 r"rerun by (the )?orchestrator|(shown|proven) from (the )?source", re.I)  # a PASS naming one of these is ISSUES or BLOCKED
META_COLS = {"id", "type", "test case", "testcase", "tc", "expected", "evidence", "screen", "note", "notes",
             "ticket", "tickets"}
SHARED = re.compile(r"^\s*(|\*|all|shared|-)\s*$", re.I)


def parse_tickets(arg, kind):
    """--tickets ABC-12:bug,ABC-30:task -> {"ABC-12": "bug", ...}; no --tickets -> {"": kind} (one ticket, no column)."""
    if not arg:
        return {"": kind}
    out = {}
    for t in re.split(r"[,\s]+", arg.strip()):
        if not t:
            continue
        tid, _, k = t.partition(":")
        k = (k or kind).lower()
        if k not in ("bug", "task", "port"):
            sys.exit(f"--tickets {t!r}: kind must be bug, task or port")
        out[tid.upper().lstrip("#")] = k
    return out


def row_tickets(cell):
    """The tickets a row covers: None = shared by the whole batch."""
    return None if SHARED.match(cell or "") else {x.upper().lstrip("#") for x in re.findall(r"#?[A-Za-z]+-\d+|#\d+", cell)}
EVIDENCE_COLS = {"evidence"}


def check_tc(path, tickets, release=False, scenarios=(), draft=False, supplement=False):
    """The verifier's TC table (markdown). Returns a summary, or exits naming what blocks a PASS.
    draft=True (`lint` before the run): only the shape and the required rows; results and evidence may still be empty.
    supplement=True: only the rows added to a commit that already passed, so no required row types or scenarios."""
    if not path:
        sys.exit("a PASS needs --tc <evidence dir>/tc.md: the verifier's TC table (wreck-it ticket lane, R2)")
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        sys.exit(f"TC table {path} does not exist")
    rows = [l.strip() for l in open(path, errors="ignore") if l.strip().startswith("|")]
    cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
    cells = [c for c in cells if not all(re.fullmatch(r":?-{2,}:?", x or "--") for x in c)]
    if len(cells) < 2:
        sys.exit(f"TC table {path} has no rows")
    head = [canon(h) for h in cells[0]]
    if "type" not in head:
        sys.exit("TC table needs a 'Type' column (Build / QA / User / Repro / Port / Impact / Edge / Crash / Perf / "
                 "Security / Regression)")
    ti = head.index("type")
    ev = [i for i, h in enumerate(head) if h in EVIDENCE_COLS]
    res = [i for i, h in enumerate(head) if h not in META_COLS]
    if not ev or not res:
        sys.exit("TC table needs result columns (iOS / Android, or Result) and an 'Evidence' column")
    tk = next((i for i, h in enumerate(head) if h in ("ticket", "tickets")), None)
    batch = [t for t in tickets if t]
    if len(batch) > 1 and tk is None:
        sys.exit("a batch (--tickets with 2+ tickets) needs a 'Ticket' column: the ticket id(s) a row tests, or '*' when shared")
    bad, types, files, pass_ids, na, build_text, tagged, texts = [], [], [], [], False, "", [], []
    base_rows = []
    base = os.path.dirname(path)
    for r in cells[1:]:
        r += [""] * (len(head) - len(r))
        types.append(canon(r[ti]))
        cov = row_tickets(r[tk]) if tk is not None else None
        tagged.append((canon(r[ti]), cov))
        texts.append(" ".join(r))
        for i in res:
            if BASE_NA.search(r[i]):
                base_rows.append(f"{r[0]} {head[i]}")
        if cov and batch and cov - set(batch):
            bad.append(f"{r[0]}: Ticket {sorted(cov - set(batch))} is not in --tickets {batch}")
        if "build" in canon(r[ti]):
            build_text += " " + " ".join(r)
        if draft:
            for i in res:
                v = re.sub(r"[*_`]", "", r[i]).strip()
                if re.match(r"(carried|same|ditto|as above|see )", v, re.I):
                    bad.append(f"{r[0]} {head[i]}: {v!r} is not a result; every row is run and recorded at this SHA")
            continue
        for j in ev:
            for tok in re.findall(r"[\w./~-]+\.(?:mp4|mov|webm|png|jpe?g|gif|log|har|txt|json|md|ips|zip)", r[j], re.I):
                if tok.startswith(("http", "/api/")):
                    continue
                f = os.path.join(base, os.path.expanduser(tok)) if not tok.startswith(("/", "~")) else os.path.expanduser(tok)
                if os.path.exists(f):
                    files.append(f)
                else:
                    bad.append(f"{r[0]}: evidence file {tok} not found next to tc.md")
        if any(re.match(r"pass\b", re.sub(r"[*_`]", "", r[i]).strip(), re.I) for i in res):
            pass_ids.append(r[0])
            motion = re.search(r"flash|flicker|splash|cold start|launch|transition|animation",
                               " ".join(r[k] for k in range(len(head)) if k not in ev and k not in res), re.I)
            if motion and not any(re.search(r"\.(mp4|mov|webm)\b", r[j], re.I) for j in ev):
                bad.append(f"{r[0]}: launch/transition/flash row needs a video; a screenshot can't show a flash")
        for i in res:
            v = re.sub(r"[*_`]", "", r[i]).strip()
            if re.match(r"pass\b", v, re.I) and not re.search(r"\bmock|\bsimulat|not run|\?(?=[\s)\].,;]|$)", v, re.I):
                if not any(r[j].strip() for j in ev):
                    bad.append(f"{r[0]} {head[i]}: Pass without evidence")
            elif re.match(r"n/?a\b\s*\S", v, re.I):
                na = True
            else:
                bad.append(f"{r[0]} {head[i]}: {v or 'empty'}")
    if bad and draft:
        sys.exit("TC table draft has problems (fix before spending device time):\n  " + "\n  ".join(bad))
    if bad:
        sys.exit("TC table blocks a PASS (a Fail or an unrun row is ISSUES or BLOCKED):\n  " + "\n  ".join(bad))
    miss_sc = [sc for sc in scenarios if not any(re.search(r"\b" + re.escape(sc) + r"\b", t) for t in texts)]
    if miss_sc:
        sys.exit(f"scenario(s) {miss_sc} from `scenarios.py pick` have no row in the table: run them or say why they are N/A")
    out = {"path": path, "rows": len(cells) - 1, "types": sorted(set(types)), "files": files, "pass_ids": pass_ids,
           "na": na, "base_rows": base_rows, "tickets": {t: k for t, k in tickets.items() if t}, "scenarios": list(scenarios)}
    if release:
        out["build_text"] = build_text
        out["tagged"] = tagged
        return out
    if supplement:
        return out
    for t, kind in tickets.items():
        need_rows(tagged, t, kind, "TC table")
    return out


def check_base_rows(tc, base_ok):
    """Rows whose result says the defect is already on the base. Inside the ticket's expected rule (QA's Expected read
    as a rule, not as the listed cases) that is a Fail at this SHA. Outside it, the writer names why, per row."""
    rows = tc.get("base_rows") or []
    named = " ".join(base_ok)
    missing = [r for r in rows if not re.search(r"(^|\s|,)" + re.escape(r.split()[0]) + r"\b", named)]
    if missing:
        sys.exit("tc.md parks these on the base: " + ", ".join(missing) + ". If the defect is inside what the ticket "
                 "expects (QA's Expected read as a rule: every error, every entry point, every locale), it is a Fail at "
                 "this SHA, whatever the base does. Otherwise pass --base-ok \"<row ID>: <why it is outside every "
                 "ticket's rule>\" for each. A ticket was reopened over rows parked this way.")
    thin = [b for b in base_ok if len(b.split(":", 1)[-1].strip()) < 15]
    if thin:
        sys.exit(f"--base-ok needs a reason per row, not a label: {thin}")


def need_rows(tagged, ticket, kind, where):
    """Rows one ticket needs. Shared rows (Ticket '*' or empty) count for every ticket in the batch, except Repro and
    Port: those test one ticket's own change, so they must name it."""
    mine = [ty for ty, cov in tagged if cov is None or not ticket or ticket in cov]
    own = [ty for ty, cov in tagged if not ticket or (cov and ticket in cov)]
    tag = f" for {ticket}" if ticket else ""
    has = lambda rows, *keys: any(x in ty for ty in rows for x in keys)
    if where == "release.md":
        need = {"Build": ("build",), "User": ("user",), "Smoke": ("smoke", "regression"), "Crash": ("crash",)}
        gone = [k for k, keys in need.items() if not has(mine, *keys)]
        if kind == "bug" and not has(own, "repro"):
            gone.append("Repro")
        if gone:
            sys.exit(f"release.md has no {gone} row(s){tag}: R3b reruns Build, Repro, User, Smoke and Crash on the shipped build")
        return
    if not has(mine, "impact", "blast"):
        sys.exit(f"TC table has no 'Impact' row{tag}: the other places the changed code reaches were not tested")
    need = {"Crash": ("crash",), "Perf": ("perf",), "Security": ("security",), "User": ("user",)}
    gone = [k for k, keys in need.items() if not has(mine, *keys)]
    if gone:
        sys.exit(f"TC table has no {gone} row(s){tag}: crash, perf and security come from the same run; User is a user's "
                 "goal-based journey (N/A <why> is allowed for crash/perf/security)")
    if not has(mine, "build"):
        sys.exit("TC table has no 'Build' row: one recording per platform of the version/build screen at the start of the run")
    if not has(mine, "regression"):
        sys.exit("TC table has no 'Regression' row: area bugs, app smoke and the existing tests were not rerun at this SHA")
    if kind == "port" and not has(own, "port"):
        sys.exit(f"TC table has no 'Port' row{tag}: the source ticket's behaviours, follow-up bugs and differences were not tested")
    if kind == "bug" and not has(own, "repro"):
        sys.exit(f"TC table has no 'Repro' row{tag} (Fail on base, Pass on head); "
                 + ("tag it with the ticket id" if ticket else "pass --kind task if this is not a bug fix"))


def check_fresh(sha, files):
    """Evidence must be recorded after the commit it verifies (old e2e evidence once stood in for a newer build)."""
    try:
        ct = int(subprocess.check_output(["git", "show", "-s", "--format=%ct", sha], text=True, stderr=subprocess.DEVNULL))
    except Exception:
        sys.exit("run verdict.py from the repo: it needs the commit time of the SHA to check the evidence is newer")
    allf = []
    for f in files:
        if os.path.isdir(f):
            allf += [os.path.join(d, n) for d, _, ns in os.walk(f) for n in ns]
        else:
            allf.append(f)
    stale = [f for f in allf if os.path.getmtime(f) < ct - 60]
    if stale:
        sys.exit(f"{len(stale)} evidence file(s) are older than commit {sha[:10]}, so they don't show this code: "
                 + ", ".join(os.path.basename(x) for x in stale[:8]))
    return len(allf)


def spot_rows(sha, pass_ids, n=2):
    import random
    ids = sorted(set(i for i in pass_ids if i))
    return sorted(random.Random(sha).sample(ids, min(n, len(ids))))


def check_spot(sha, tc, spots):
    want = spot_rows(sha, tc["pass_ids"])
    got = {}
    for sp in spots:
        m = re.match(r"\s*(\S+)\s+(ok|mismatch)\s+(\S.*)", sp, re.I)
        if not m:
            sys.exit(f'--spot must be "<ID> ok|mismatch <what the frames show>": {sp!r}')
        got[m.group(1)] = (m.group(2).lower(), m.group(3))
    missing = [i for i in want if i not in got]
    if missing:
        sys.exit(f"spot check missing for {missing} (run `verdict.py spot {sha[:10]} --tc <tc.md>` for the rows to check)")
    bad = [f"{i}: {got[i][1]}" for i in want if got[i][0] != "ok"]
    if bad:
        sys.exit("spot check found evidence that does not show the row (ISSUES): " + "; ".join(bad))
    return {i: got[i][1][:200] for i in want}


RISK_LABELS = ["Unplanned diff", "Behaviour change", "Not checked", "Found on the way", "Release", "Watch", "Level",
               "Retest by QA"]


def check_risk(path, tc=None):
    """The verifier's post-run risk (wreck-it R5): every label present with an answer."""
    if not path:
        sys.exit("a PASS needs --risk <evidence dir>/risk.md: the risk after the run (wreck-it ticket lane, R5)")
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        sys.exit(f"risk file {path} does not exist")
    text = open(path, errors="ignore").read()
    if ALIASES:  # "<your label>: ..." -> "<English label>: ..."
        def _line(l):
            m = re.match(r"^(\W*)([^:：]+?)(\s*[:：].*)$", l)
            return m.group(1) + canon(m.group(2)) + m.group(3) if m else l
        text = "\n".join(_line(l) for l in text.splitlines())
    out, missing = {}, []
    for lab in RISK_LABELS:
        m = re.search(r"^\W*" + re.escape(lab) + r"\W*[:：]\s*(\S.*)$", text, re.I | re.M)
        if m:
            out[lab] = m.group(1).strip()[:200]
        else:
            missing.append(lab)
    if missing:
        sys.exit(f"risk.md is missing or leaves empty: {missing} (write 'none' when there is nothing)")
    if not re.match(r"\W*(L|M|H|low|medium|high)\b", out["Level"], re.I):
        sys.exit(f"risk.md 'Level' must start with L/M/H: {out['Level']!r}")
    qa = out["Retest by QA"]
    if tc and re.match(r"\W*(" + NONE + r")\b", qa, re.I) and tc.get("base_rows"):
        sys.exit("risk.md says 'Retest by QA: none', but rows were parked as a base defect: "
                 f"{tc['base_rows']}. List them for QA in words QA can test")
    if tc and re.match(r"\W*(" + NONE + r")\b", qa, re.I) and tc["na"]:
        sys.exit("risk.md says 'Retest by QA: none', but the table has N/A rows: list those rows for QA")
    return {"path": path, "level": out["Level"], "not_checked": out["Not checked"], "qa": qa}
NATIVE = re.compile(r"(^|/)(ios|android)/|Podfile|\.podspec$|(^|/)app\.(json|config\.[jt]s)$|(^|/)plugins/|"
                    r"(^|/)patches/|\.(gradle|kts|pbxproj|plist|entitlements|xcconfig|m|mm|swift|kt|java)$|(^|/)eas\.json$")
WEB = re.compile(r"(^|/)(next|vite|nuxt|astro)\.config|(^|/)(pages|public)/")


def suggest_channel(base, head):
    """Which release channel the diff needs (wreck-it R3b). Prints the reasons; the verifier confirms."""
    names = subprocess.check_output(["git", "diff", "--name-only", base, head], text=True).split()
    if not names:
        return "none", ["no files changed"]
    pkgs = subprocess.check_output(["git", "ls-files", "*package.json"], text=True).split()
    ota = any(re.search(r'"(expo-updates|react-native-code-push|@better-update/[^"]+|@hot-updater/[^"]+)"', open(f, errors="ignore").read()) for f in pkgs if os.path.exists(f))
    mobile = any(re.search(r'"(react-native|expo)"', open(f, errors="ignore").read()) for f in pkgs if os.path.exists(f))
    native = [n for n in names if NATIVE.search(n)]
    deps = [n for n in names if n.endswith("package.json") or n.endswith(("bun.lock", "yarn.lock", "package-lock.json"))]
    code = [n for n in names if not re.search(r"\.(md|txt)$|(^|/)(docs?|__tests__|tests?|e2e)/|\.test\.|\.spec\.", n)]
    if not code:
        return "none", ["only docs/tests changed"]
    why = []
    if mobile:
        if native:
            return "binary", [f"native files changed: {native[:6]}"]
        if deps:
            why.append(f"dependency files changed {deps[:4]}: a new native module needs a binary; check `bunx expo-updates fingerprint:generate` (or @expo/fingerprint) base vs head")
        if not ota:
            return "binary", why + ["the app has no OTA library (expo-updates, CodePush, ...): no OTA"]
        return "ota", why + ["JS/assets only and the app has OTA"]
    if any(WEB.search(n) for n in names):
        return "web", why + ["web app files changed"]
    return "service", why + ["not a mobile app: deploy to the env QA uses"]


def check_release(path, tickets, sha):
    """wreck-it R3b: the short table rerun on what QA gets (OTA / binary / deploy). Returns a summary or exits."""
    if not path:
        sys.exit("a release PASS needs --release <evidence dir>/release.md (wreck-it ticket lane, R3b)")
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        sys.exit(f"release file {path} does not exist")
    text = open(path, errors="ignore").read()
    ch = re.search(r"^\W*channel\W*[:：]\s*(ota|binary|web|service|none)\b\s*(.*)$", text, re.I | re.M)
    if not ch:
        sys.exit("release.md needs a 'Channel: ota|binary|web|service|none' line")
    channel = ch.group(1).lower()
    if channel == "none":
        if len(ch.group(2).strip()) < 8:
            sys.exit("'Channel: none' needs the reason on the same line (what ships nothing)")
        return {"path": path, "channel": "none", "why": ch.group(2).strip()[:200], "na": False, "files": []}
    pub = re.search(r"^\W*published\W*[:：]\s*(\S+)", text, re.I | re.M)
    if not pub:
        sys.exit("release.md needs a 'Published: <ISO time>' line: when the OTA / build / deploy went out")
    try:
        pts = dt.datetime.fromisoformat(pub.group(1).replace("Z", "+00:00")).timestamp()
    except ValueError:
        sys.exit(f"'Published' is not an ISO time: {pub.group(1)!r}")
    tc = check_tc(path, tickets, release=True)
    for t, kind in tickets.items():
        need_rows(tc["tagged"], t, kind, "release.md")
    ids = {"ota": r"update group|ota\b|update id|runtime", "binary": r"\(\d+\)|build\s*\d+|testflight|play|internal",
           "web": r"\b[0-9a-f]{7,40}\b|deploy", "service": r"\b[0-9a-f]{7,40}\b|image|tag|version"}[channel]
    if not re.search(ids, tc["build_text"], re.I):
        sys.exit(f"the Build row does not name what shipped on channel {channel} (update group / build number / deploy SHA)")
    allf = []
    for f in tc["files"]:
        allf += [os.path.join(d, n) for d, _, ns in os.walk(f) for n in ns] if os.path.isdir(f) else [f]
    old = [f for f in allf if os.path.getmtime(f) < pts - 60]
    if old:
        sys.exit(f"{len(old)} release evidence file(s) are older than the publish time, so they show the local build: "
                 + ", ".join(os.path.basename(x) for x in old[:8]))
    return {"path": path, "channel": channel, "published": pub.group(1), "rows": tc["rows"], "na": tc["na"],
            "files": tc["files"], "pass_ids": tc["pass_ids"], "tickets": tc["tickets"]}


def local_pass(v, ticket=""):
    for e in [v] + list(v.get("history", [])):
        if e.get("verdict") == "PASS" and (not ticket or not e.get("tickets") or ticket in e["tickets"]):
            return e
    return None


def has_pass(v, stage, ticket=""):
    """Newest PASS (or waiver) for the stage. With a ticket: the newest one that lists it, so a batch can be
    gated ticket by ticket at one head SHA (each write lists the tickets ready so far; shared rows are reused)."""
    for e in ([v] + list(reversed(v.get("history", [])))) if v else []:
        if ticket and e.get("tickets") and ticket not in e["tickets"]:
            continue
        if e.get("verdict") == "WAIVED":
            if e.get("waive_stage") != "release":
                return e
            # R3b-only waiver: counts for resolve, and only on top of a local PASS that lists the ticket
            if stage == "release" and local_pass(v, ticket):
                return e
            continue
        if e.get("verdict") == "PASS" and (stage == "local" or e.get("stage") == "release"):
            return e
    return None


def batch_tickets(v, stage):
    """Every ticket any PASS of this stage at this SHA lists."""
    out = {}
    for e in ([v] + list(v.get("history", []))) if v else []:
        if e.get("verdict") == "PASS" and (stage == "local" or e.get("stage") == "release"):
            out.update(e.get("tickets") or {})
    return out


MAX_DELTA = 300  # changed lines (added + deleted) a delta re-verify may cover; more needs a full verifier
os.makedirs(DIR, exist_ok=True)


def full_sha(sha):
    try:
        return subprocess.check_output(["git", "rev-parse", "--verify", sha + "^{commit}"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        if len(sha) == 40:
            return sha
        sys.exit(f"cannot resolve {sha} here; run inside the repo or pass the full 40-char sha")


def path_for(sha):
    return os.path.join(DIR, sha + ".json")


def load(sha):
    p = path_for(sha)
    return json.load(open(p)) if os.path.exists(p) else None


def save(sha, entry):
    old = load(sha)
    if old:
        entry["history"] = old.get("history", []) + [{k: v for k, v in old.items() if k != "history"}]
    json.dump(entry, open(path_for(sha), "w"), indent=1)
    print(path_for(sha))


def transcripts_recent(hours=48):
    import glob, time
    cut = time.time() - hours * 3600
    for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")):
        if os.path.getmtime(f) >= cut:
            yield f


def user_said(quote):
    """True when `quote` is in a message the user typed (not a tool result) in a recent session."""
    q = " ".join(quote.split())
    for f in transcripts_recent():
        for line in open(f, errors="ignore"):
            if '"type":"user"' not in line.replace(" ", ""):
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("type") != "user" or e.get("isMeta"):
                continue
            c = e.get("message", {}).get("content")
            texts = [c] if isinstance(c, str) else [b.get("text", "") for b in (c or []) if isinstance(b, dict) and b.get("type") == "text"]
            if any(q in " ".join(t.split()) for t in texts):
                return f
    return None


def verifier_transcript(verifier):
    """The verifier's own transcript: a Claude subagent id, a Codex session id, or a .jsonl path under a known root."""
    return code_review.transcript_path(verifier)


def check_code_review(sha, path, dismissals, verifier=""):
    """A fresh agent (not the verifier) reviewed this exact commit, read every changed file, and every critical/high
    finding is fixed or dismissed with a reason."""
    if not path:
        sys.exit("a PASS needs --code-review <review-<sha12>.json> from scripts/code_review.py record (the code-review lane)")
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        sys.exit(f"code review file does not exist: {path}")
    if os.path.basename(path) != f"review-{sha[:12]}.json":
        sys.exit(f"{os.path.basename(path)} is not the review of {sha[:12]}; review this commit with code_review.py")
    r = json.load(open(path))
    if r.get("head") != sha:
        sys.exit(f"the review is of {str(r.get('head'))[:12]}, not {sha[:12]}")
    if verifier and r.get("reviewer"):
        vt, rt = code_review.transcript_path(verifier), code_review.transcript_path(r["reviewer"])
        if r["reviewer"].removeprefix("agent-") == verifier.removeprefix("agent-") or (vt and vt == rt):
            sys.exit("the code reviewer and the verifier are the same agent; use two fresh agents")
    d, _, _, label = code_review.verify_review(r.get("reviewer", ""), r.get("message_id"), r.get("review_sha256"))
    if r.get("files_missing"):
        sys.exit(f"the reviewer did not read {len(r['files_missing'])} changed file(s): {r['files_missing'][:8]}")
    fs = d.get("comments") or []
    key = lambda f: f"{f.get('path')}:{f.get('line', 0)}"
    blocking = [f for f in fs if str(f.get("severity", "")).lower() in ("critical", "high")]
    open_ = [f for f in blocking if not any(x.split()[0] == key(f) and len(x.split()) > 1 for x in dismissals)]
    if open_:
        lines = "\n".join(f"  {f['severity']} {key(f)} {str(f.get('title', ''))[:110]}" for f in open_)
        sys.exit(f"the review has {len(open_)} critical/high finding(s) not fixed or dismissed:\n{lines}\n"
                 "Fix them (new commit, new review), or dismiss a false positive with --dismiss \"<path>:<line> <why>\".")
    counts = {}
    for f in fs:
        k = str(f.get("severity", "?")).lower()
        counts[k] = counts.get(k, 0) + 1
    return {"file": path, "reviewer": label, "counts": counts, "dismissed": dismissals}


def check_carries(sha, prior_arg):
    """The prior live verdict this delta re-verify builds on: what changed since, and the chain back to a full run."""
    prior = full_sha(prior_arg)
    if prior == sha:
        sys.exit("--carries names the same commit; a verdict for this sha is just `write` again")
    pv = load(prior)
    if not pv:
        sys.exit(f"no verdict for {prior[:10]}: a delta re-verify needs the prior commit's live verdict")
    if pv["verdict"] not in ("PASS", "ISSUES") or not pv.get("evidence"):
        sys.exit(f"prior verdict is {pv['verdict']} without live evidence; only a PASS or ISSUES that ran live can be carried. "
                 "Run a full verifier.")
    if subprocess.run(["git", "merge-base", "--is-ancestor", prior, sha]).returncode != 0:
        sys.exit(f"{prior[:10]} is not an ancestor of {sha[:10]} (rebase or another branch): run a full verifier")
    num = subprocess.check_output(["git", "diff", "--numstat", prior, sha], text=True)
    files, lines = [], 0
    for row in num.splitlines():
        a, d, f = row.split("\t", 2)
        files.append(f)
        lines += (int(a) if a.isdigit() else 0) + (int(d) if d.isdigit() else 0)
    if lines > MAX_DELTA:
        sys.exit(f"{lines} lines changed since {prior[:10]} (> {MAX_DELTA}): too much for a delta re-verify, run a full verifier")
    return {"prior": prior, "prior_verdict": pv["verdict"], "full_run": pv.get("carries", {}).get("full_run", prior),
            "delta_files": files, "delta_lines": lines}


def check_verifier(verifier, sha):
    t = verifier_transcript(verifier)
    if not t:
        sys.exit(f"no transcript for verifier {verifier!r}: pass the subagent's agent id, the Codex session id, "
                 "or the path to the verifier's transcript. A PASS must come from a verifier that ran.")
    text = open(t, errors="ignore").read()
    if sha[:7] not in text:
        sys.exit(f"the verifier's transcript {t} never mentions {sha[:10]}; it did not verify this commit")
    return f"{verifier} ({t})"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def write_supplement(a, sha):
    """Rows added to a commit that already passed (QA reopened a ticket, or a ticket in test lacks cases). The commit is
    merged and built, so its hash and its passed rows stand; only the new rows run, on the same build."""
    prior = load(sha)
    stage = "release" if has_pass(prior, "release") else "local" if has_pass(prior, "local") else None
    if not stage:
        sys.exit(f"no PASS at {sha[:10]} to add rows to. Changed code is a new commit: verify it (R4 / --carries)")
    base = has_pass(prior, stage)
    tks = parse_tickets(a.tickets, a.kind)
    passed = batch_tickets(prior, stage)
    extra = sorted(t for t in tks if t and passed and t not in passed)
    if extra:
        sys.exit(f"--tickets {extra} never passed at {sha[:10]} ({sorted(passed)} did): a supplement adds rows to a ticket "
                 "that passed at this commit")
    if a.verdict != "PASS":
        entry = {"sha": sha, "verdict": a.verdict, "stage": stage, "verifier": a.verifier, "note": a.note, "ts": now(),
                 "tickets": {t: k for t, k in tks.items() if t}, "supplement": True}
        return save(sha, entry)
    if GAP.search(a.note) and not a.gap_ok.strip():
        sys.exit(f"the note names a gap or defect ({GAP.search(a.note).group(0)!r}): that is ISSUES or BLOCKED")
    ev = [os.path.abspath(os.path.expanduser(e)) for e in a.evidence]
    if not ev or any(not os.path.exists(e) for e in ev):
        sys.exit("a supplement PASS needs --evidence paths that exist")
    verifier = check_verifier(a.verifier, sha)
    tc = check_tc(a.tc, tks, supplement=True)
    check_base_rows(tc, a.base_ok)
    risk = check_risk(a.risk, tc) if a.risk else base.get("risk")
    nfiles = check_fresh(sha, tc["files"] + ev)
    spot = check_spot(sha, tc, a.spot)
    entry = {k: v for k, v in base.items() if k not in ("history", "ts", "note", "verifier", "evidence")}
    entry.update({"verdict": "PASS", "verifier": verifier, "evidence": ev, "note": a.note, "ts": now(),
                  "risk": risk, "supplement": {"tc": tc, "spot": spot, "evidence_files_checked": nfiles,
                                               "adds_to": base.get("ts"), "base_ok": a.base_ok}})
    save(sha, entry)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("sha")
    w.add_argument("verdict", choices=["PASS", "ISSUES", "BLOCKED"])
    w.add_argument("--verifier", required=True)
    w.add_argument("--evidence", action="append", default=[])
    w.add_argument("--note", default="")
    w.add_argument("--code-review", default="", help="review-<sha12>.json from code_review.py record (required for PASS)")
    w.add_argument("--dismiss", action="append", default=[], help='"<path>:<line> <why it is a false positive>"')
    w.add_argument("--gap-ok", default="", help="why a gap/defect phrase in --note is not something a user hits")
    w.add_argument("--base-ok", action="append", default=[],
                   help='"<row ID>: <why this base defect is outside every ticket\'s expected rule>", one per row tc.md parks on the base')
    w.add_argument("--supplement", action="store_true",
                   help="rows added to a commit that already has a PASS (merged and built: the hash stays). --tc holds "
                        "only the new rows; the passed rows are not rerun")
    w.add_argument("--carries", default="", help="prior sha whose live verdict this delta re-verify builds on")
    w.add_argument("--tc", default="", help="the verifier's TC table, tc.md (required for PASS)")
    w.add_argument("--kind", choices=["bug", "task", "port"], default="bug",
                   help="bug needs a Repro row, port a Port row; every kind needs Impact and Regression rows")
    w.add_argument("--risk", default="", help="the verifier's risk.md after the run (required for PASS)")
    w.add_argument("--spot", action="append", default=[], help='"<ID> ok|mismatch <what the frames show>", for the rows `spot` picks')
    w.add_argument("--tickets", default="", help="a release batch: ABC-12:bug,ABC-30:task (tc.md then needs a Ticket column)")
    w.add_argument("--scenarios", default="", help="scenario ids from `scenarios.py pick` (S1,S2): each needs a row")
    sp = sub.add_parser("spot", help="print the TC rows whose evidence must be spot-checked before a PASS")
    sp.add_argument("sha")
    sp.add_argument("--tc", required=True)
    rl = sub.add_parser("release", help="R3b: the short table rerun on the shipped OTA / binary / deploy")
    rl.add_argument("sha")
    rl.add_argument("verdict", choices=["PASS", "ISSUES", "BLOCKED"])
    rl.add_argument("--verifier", required=True)
    rl.add_argument("--release", default="", help="release.md (Channel, Published, Build/Repro/User/Smoke/Crash rows)")
    rl.add_argument("--risk", default="", help="risk.md, updated after the release run")
    rl.add_argument("--kind", choices=["bug", "task", "port"], default="bug")
    rl.add_argument("--tickets", default="", help="same batch as the local PASS: ABC-12:bug,ABC-30:task")
    rl.add_argument("--note", default="")
    chn = sub.add_parser("channel", help="suggest the R3b channel (ota / binary / web / service / none) from the diff")
    chn.add_argument("base")
    chn.add_argument("sha")
    wv = sub.add_parser("waive")
    wv.add_argument("sha")
    wv.add_argument("--quote", required=True)
    wv.add_argument("--stage", choices=["all", "release"], default="all",
                    help="release: waive only the R3b release run; Resolved still needs a local PASS listing the ticket")
    ck = sub.add_parser("check")
    ck.add_argument("sha")
    ck.add_argument("--for", dest="purpose", choices=["merge", "resolve"], default="merge",
                    help="merge/publish needs the local PASS; Resolved, Ready for QA and the ticket comment need the release PASS")
    ck.add_argument("--ticket", default="", help="the ticket being resolved: a batch verdict must list it")
    ln = sub.add_parser("lint", help="check tc.md before the device run (shape, required rows); --final: the same "
                        "TC checks `write PASS` runs, so a format reject never costs another run")
    ln.add_argument("sha")
    ln.add_argument("--tc", required=True)
    ln.add_argument("--kind", choices=["bug", "task", "port"], default="bug")
    ln.add_argument("--tickets", default="")
    ln.add_argument("--scenarios", default="")
    ln.add_argument("--final", action="store_true", help="after the run: results, evidence files and their freshness too")
    sub.add_parser("show").add_argument("sha")
    a = ap.parse_args()
    sha = full_sha(a.sha)

    if a.cmd == "write" and a.supplement:
        write_supplement(a, sha)
    elif a.cmd == "write":
        ev = [os.path.abspath(os.path.expanduser(e)) for e in a.evidence]
        missing = [e for e in ev if not os.path.exists(e)]
        if missing:
            sys.exit(f"evidence path(s) do not exist: {missing}")
        if a.verdict == "PASS" and not ev:
            sys.exit("a PASS needs at least one --evidence path")
        car = check_carries(sha, a.carries) if a.carries else None
        if a.verdict == "PASS" and GAP.search(a.note) and not a.gap_ok.strip():
            sys.exit(f"the note names a gap or defect ({GAP.search(a.note).group(0)!r}): a defect a user would hit is ISSUES, "
                     "a load-bearing part not run is BLOCKED. If the phrase is about something else, pass --gap-ok \"<why>\".")
        if a.verdict == "PASS":
            raw_verifier = a.verifier
            a.verifier = check_verifier(a.verifier, sha)
            cr = check_code_review(sha, a.code_review, a.dismiss, raw_verifier)
            tc = check_tc(a.tc, parse_tickets(a.tickets, a.kind),
                          scenarios=[x for x in re.split(r"[,\s]+", a.scenarios.upper()) if x])
            check_base_rows(tc, a.base_ok)
            risk = check_risk(a.risk, tc)
            nfiles = check_fresh(sha, tc["files"] + ev)
            spot = check_spot(sha, tc, a.spot)
        entry = {"sha": sha, "verdict": a.verdict, "stage": "local", "verifier": a.verifier, "evidence": ev, "note": a.note,
                 "ts": now(), "tickets": parse_tickets(a.tickets, a.kind) if a.tickets else {}}
        if a.verdict == "PASS":
            entry["code_review"] = cr
            entry["tc"] = tc
            entry["risk"] = risk
            entry["spot"] = spot
            entry["evidence_files_checked"] = nfiles
        if car:
            entry["carries"] = car
        if a.gap_ok.strip():
            entry["gap_ok"] = a.gap_ok.strip()
        if a.base_ok:
            entry["base_ok"] = a.base_ok
        save(sha, entry)
    elif a.cmd == "release":
        prior = load(sha)
        local = has_pass(prior, "local")
        if not local:
            sys.exit(f"no local PASS for {sha[:10]}: R3b runs after verify-gate's local run passed and the change shipped")
        tks = parse_tickets(a.tickets, a.kind)
        passed = batch_tickets(prior, "local")
        extra = sorted(t for t in tks if t and t not in passed)
        if extra:
            sys.exit(f"--tickets {extra} have no local PASS at {sha[:10]} (local PASS covers {sorted(passed)}): "
                     "a ticket ships only after its local rows passed")
        entry = {"sha": sha, "verdict": a.verdict, "stage": "release", "verifier": a.verifier, "note": a.note, "ts": now(),
                 "local_ts": local.get("ts"), "tickets": {t: k for t, k in tks.items() if t}}
        if a.verdict == "PASS":
            if GAP.search(a.note):
                sys.exit(f"the note names a gap or defect ({GAP.search(a.note).group(0)!r}): that is ISSUES or BLOCKED")
            entry["verifier"] = check_verifier(a.verifier, sha)
            rel = check_release(a.release, tks, sha)
            na = rel["na"] or bool(local.get("tc", {}).get("na"))
            entry["release"] = {k: v for k, v in rel.items() if k != "files"}
            entry["risk"] = check_risk(a.risk, {"na": na}) if rel["channel"] != "none" or a.risk else local.get("risk")
            for k in ("code_review", "tc", "spot"):
                if k in local:
                    entry[k] = local[k]
        save(sha, entry)
    elif a.cmd == "channel":
        ch, why = suggest_channel(full_sha(a.base), sha)
        print(ch)
        for w_ in why:
            print("  " + w_)
    elif a.cmd == "lint":
        sc = [x for x in re.split(r"[,\s]+", a.scenarios.upper()) if x]
        tc = check_tc(a.tc, parse_tickets(a.tickets, a.kind), scenarios=sc, draft=not a.final)
        if a.final:
            check_fresh(sha, tc["files"])
        print(f"ok: {tc['rows']} rows, types {', '.join(tc['types'])}" + (", evidence fresh" if a.final else " (draft)"))
        if tc.get("base_rows"):
            print("parked on the base (each needs --base-ok at write, or becomes a Fail if it is inside what the ticket "
                  "expects):\n  " + "\n  ".join(tc["base_rows"]))
    elif a.cmd == "spot":
        tc = check_tc(a.tc, {"": "task"}, release=True)
        for i in spot_rows(sha, tc["pass_ids"]):
            print(i)
    elif a.cmd == "waive":
        src = user_said(a.quote)
        if not src:
            sys.exit("that quote is not in any message the user typed in the last 48h. Only the user's own words can waive the gate.")
        save(sha, {"sha": sha, "verdict": "WAIVED", "verifier": "user", "quote": a.quote, "transcript": src, "ts": now(),
                   "waive_stage": a.stage})
    elif a.cmd == "show":
        print(json.dumps(load(sha), indent=1))
    elif a.cmd == "check":
        v = load(sha)
        if not v:
            print(f"no verdict for {sha[:10]}")
            sys.exit(1)
        tid = a.ticket.upper().lstrip("#")
        ok = has_pass(v, "release" if a.purpose == "resolve" else "local", tid)
        if not ok and a.purpose == "resolve" and has_pass(v, "local", tid):
            print(f"local PASS only for {sha[:10]}: Resolved / Ready for QA / the ticket comment need the R3b release run "
                  "(`verdict.py release`): testing on what QA gets is the bar")
            sys.exit(1)
        if not ok and tid and has_pass(v, "release" if a.purpose == "resolve" else "local"):
            st = "release" if a.purpose == "resolve" else "local"
            print(f"the {st} PASSes at {sha[:10]} cover {sorted(batch_tickets(v, st))}, not {tid}: run its own rows "
                  "(Repro/Port/QA) and write a verdict that lists it; the shared rows are reused")
            sys.exit(1)
        if ok:
            v = ok
            c = v.get("carries")
            extra = f" (delta over {c['prior'][:10]}: {c['delta_lines']} lines in {len(c['delta_files'])} files)" if c else ""
            print(f"{v['verdict']} ({v.get('stage', 'local')}) by {v['verifier']} at {v['ts']}{extra}")
            return
        print(f"{v['verdict']} by {v['verifier']}: {v.get('note', '')}")
        sys.exit(1)


if __name__ == "__main__":
    main()
