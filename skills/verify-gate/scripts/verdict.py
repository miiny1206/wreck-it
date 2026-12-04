#!/usr/bin/env python3
"""The gate. Reads qa.json (the one file a wreck-it run fills), checks it like a script, not like a
reviewer, and records a verdict per commit that merge and ticket hooks can ask about.

  verdict.py prove  <qa.json>                        run proof.command at proof.cwd, write proof.log (sha, exit)
  verdict.py status <qa.json> [--stage merge|ready]  next steps in v2 order, then what is missing; never records
  verdict.py record <qa.json> --stage merge|ready --verifier <agent id>   check, then record PASS or ISSUES
  verdict.py check  <sha> [--for merge|resolve] [--ticket APP-1]            exit 0 if a PASS covers it
  verdict.py waive  <sha> --quote "<the user's own words>" [--ticket APP-1] the user, and only the user, skips it
  verdict.py ships   <qa.json>                       what QA gets from this diff: ota, binary or deploy
  verdict.py shipped <qa.json> -- ota --url .. --runtime .. --platform ios [--channel ..]   after the publish:
  verdict.py shipped <qa.json> -- binary <ipa|apk> [--version ..] [--build ..]            artifact_check.py reads
  verdict.py shipped <qa.json> --ref "TestFlight 6.2.8 (27)" --quote "<the user's words>"  the artifact, or the
                                                                       user says it is out; no refilm either way

Stage merge: proof at the SHA, repro red on base for bugs, every case filmed on a release build of the SHA
or marked "not filmed: <why>". Stage ready: the same cases on a local release build of the SHA, plus the
handoff (the 7 questions QA used to ask back); it never waits for an upload. Moving the ticket (check --for
resolve) needs that ready PASS plus `shipped`: the OTA or binary QA installs is out and is the same build.
Verdicts: ~/.claude/verdicts/<sha>.json.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

DIR = os.path.expanduser(os.environ.get("WRECKIT_VERDICTS", "~/.claude/verdicts"))
TICKET = re.compile(r"^#?[A-Za-z][A-Za-z0-9]*-\d+$|^#?\d+$")
TECHNIQUES = {"example", "property", "model", "fuzz", "metamorphic", "golden", "contract", "simulation",
              "mutation", "chaos", "shadow", "differential", "load"}
PASSES = ("pass", "pass, known risk", "pass after a fix")
VI = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹĂÂĐÊÔƠƯ]")
NOT_FILMED = re.compile(r"^not filmed\s*[:(—-]\s*\S", re.I)


def git(*a, cwd=None):
    return subprocess.check_output(["git", *a], text=True, cwd=cwd, stderr=subprocess.DEVNULL).strip()


def full_sha(sha, cwd=None):
    try:
        return git("rev-parse", "--verify", sha + "^{commit}", cwd=cwd)
    except Exception:
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            return sha
        sys.exit(f"cannot resolve {sha} here; run inside the repo or pass the full 40-char sha")


def load_qa(path):
    qa = json.load(open(path))
    qa["_dir"] = os.path.dirname(os.path.abspath(path))
    return qa


def rel(qa, p):
    return p if os.path.isabs(p) else os.path.join(qa["_dir"], p)


def strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for k, v in o.items():
            if not k.startswith("_"):
                yield from strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from strings(v)


def commit_time(qa):
    sha = qa.get("build", {}).get("commit", "")
    try:
        return int(git("show", "-s", "--format=%ct", sha, cwd=qa.get("proof", {}).get("cwd")))
    except Exception:
        return 0


def repro_runs(log):
    """`prove` writes one line per repro: repro\t<base>\t<head>\t<command>. Only these count; the
    base/head fields a writer types into qa.json do not."""
    runs = {}
    for line in open(log, errors="ignore"):
        if line.startswith("repro\t"):
            _, b, h, cmd = line.rstrip("\n").split("\t", 3)
            runs[cmd] = (b, h)
    return runs


NATIVE = re.compile(r"(^|/)(ios|android)/|Podfile|\.podspec$|(^|/)app\.(json|config\.[jt]s)$|(^|/)[\w.-]*plugins?/|"
                    r"(^|/)patches/|\.(gradle|kts|pbxproj|plist|entitlements|xcconfig|m|mm|swift|kt|java)$|(^|/)eas\.json$")
TESTISH = re.compile(r"\.(md|txt)$|(^|/)(docs?|__tests__|__mocks__|tests?|e2e|fixtures?|__fixtures__)/|\.(test|spec)\.")
WEB = re.compile(r"(^|/)(next|vite|nuxt|astro)\.config|(^|/)(pages|public)/")


def suggest_channel(base, head, cwd=None):
    """What QA gets for this diff. Native files or a dependency change mean a binary; JS only means OTA when
    the app has an OTA library. The writer confirms it in build.ships."""
    names = git("diff", "--name-only", base, head, cwd=cwd).split()
    if not names:
        return "none", ["no files changed"]
    pkgs = [os.path.join(git("rev-parse", "--show-toplevel", cwd=cwd), f) for f in git("ls-files", "*package.json", cwd=cwd).split()]
    read = lambda f: open(f, errors="ignore").read() if os.path.exists(f) else ""
    ota = any(re.search(r'"(expo-updates|react-native-code-push|@better-update/[^"]+|@hot-updater/[^"]+)"', read(f)) for f in pkgs)
    mobile = any(re.search(r'"(react-native|expo)"', read(f)) for f in pkgs)
    code = [n for n in names if not TESTISH.search(n)]
    # test fixtures (a sample Xcode project, a Podfile under __tests__) are not what the app ships
    native = [n for n in code if NATIVE.search(n)]
    deps = [n for n in code if n.endswith(("package.json", "bun.lock", "yarn.lock", "package-lock.json"))]
    if not code:
        return "none", ["only docs/tests changed"]
    if mobile:
        if native:
            return "binary", [f"native files changed: {native[:6]}"]
        if deps:
            return "binary", [f"dependency files changed {deps[:4]}: a binary unless the runtime fingerprint is "
                              f"unchanged (`bunx @expo/fingerprint` base vs head); then set ships ota with ships_reason"]
        if not ota:
            return "binary", ["the app has no OTA library"]
        return "ota", ["JS/assets only and the app has OTA"]
    return "deploy", ["web app or service: deploy to the env QA uses"]


def publish_step(b):
    ships = b.get("ships")
    if ships == "binary":
        return ("tell the user: a NEW BINARY is needed (version, build number, which brands); they build and upload; "
                "then `verdict.py shipped qa.json -- binary <ipa|apk>` or `--ref ... --quote \"<their words>\"`")
    if ships == "ota":
        return ("publish the OTA only if the user already said so for this run, else ask; then "
                "`verdict.py shipped qa.json -- ota --url <manifest> --runtime <rt> --platform <p> --channel <ch>`")
    if ships == "deploy":
        return "deploy to QA's env (ask first), then `verdict.py shipped qa.json --ref <deploy id> --quote \"<user's words>\"`"
    if ships == "none":
        return "nothing to publish: `verdict.py shipped qa.json --ref none`"
    return "set build.ships (`verdict.py ships qa.json`)"


def config():
    try:
        return json.load(open(os.path.expanduser("~/.config/wreck-it/config.json")))
    except Exception:
        return {}


# ---------------------------------------------------------------- checks
def check_proof(qa, out):
    pr = qa.get("proof") or {}
    try:
        if pr.get("cwd") and os.path.exists(swap_marker(pr["cwd"])):
            out.append(f"{pr['cwd']} still holds base files from an interrupted prove: run `verdict.py prove` (it restores HEAD first)")
    except Exception:
        pass
    sha = qa.get("build", {}).get("commit", "")
    log = rel(qa, pr.get("log", "proof.log"))
    if not pr.get("command"):
        out.append("proof.command missing: one command that runs every machine test for this change")
    elif not os.path.exists(log):
        out.append("proof.log missing: run `verdict.py prove qa.json` (the verifier runs it, not the writer)")
    else:
        head = open(log, errors="ignore").read(4000)
        m = re.search(r"^sha=(\w+)", head, re.M)
        e = re.search(r"^exit=(\d+)", head, re.M)
        if not m or not sha or not m.group(1).startswith(sha[:12]) and not sha.startswith(m.group(1)[:12]):
            out.append(f"proof.log was run at {m.group(1)[:10] if m else '?'}, build.commit is {sha[:10]}")
        if not e or e.group(1) != "0":
            out.append(f"proof.command exited {e.group(1) if e else '?'} (see proof.log)")
        if re.search(r"^dirty=yes", head, re.M):
            out.append("proof.log was run on a dirty tree (uncommitted or untracked files): commit, then prove again")
    ran = repro_runs(log) if os.path.exists(log) else {}
    for t in qa.get("tickets", []):
        if t.get("kind") == "bug":
            reps = [r for r in pr.get("repro", []) if r.get("ticket") == t["id"]]
            if not reps and not pr.get("repro_none", {}).get(t["id"]):
                out.append(f"{t['id']}: no repro test (red on base, green on head), and no proof.repro_none reason")
            for r in reps:
                if not r.get("command") or not r.get("files"):
                    out.append(f"{t['id']}: repro {r.get('test')} needs 'command' (runs only this test) and 'files' "
                               f"(the test files), so `prove` runs it on base itself")
                    continue
                got = ran.get(r["command"])
                if not got:
                    out.append(f"{t['id']}: repro {r.get('test')} has no base/head run in proof.log; run `verdict.py prove`")
                elif got != ("fail", "pass"):
                    out.append(f"{t['id']}: repro {r.get('test')} ran base={got[0]} head={got[1]} in proof.log; "
                               f"it must fail on base and pass on head")
        techs = [x for x in pr.get("techniques", []) if t["id"] in x.get("tickets", [t["id"]])]
        if not techs and not (pr.get("techniques_none") or {}).get(t["id"]):
            out.append(f"{t['id']}: no machine technique recorded (property/model/fuzz/metamorphic/golden/"
                       f"contract/simulation/mutation), and no proof.techniques_none reason")
        for x in techs:
            if x.get("name") not in TECHNIQUES:
                out.append(f"proof technique '{x.get('name')}' is not one of {sorted(TECHNIQUES)}")
            if x.get("name") in ("property", "model", "fuzz", "simulation") and not x.get("runs"):
                out.append(f"{t['id']}: {x.get('name')} test without a run count (runs)")
            if not str(x.get("result", "")).lower().startswith(("pass", "fixed")):
                out.append(f"{t['id']}: {x.get('name')} result is '{x.get('result')}'")
    mu = pr.get("mutation")
    if mu and mu.get("survivors_unexplained"):
        out.append(f"mutation: {mu['survivors_unexplained']} survivors neither killed nor explained")


def cell_ok(qa, case, plat, out, need_newer):
    v = case.get(plat, "")
    if not v:
        out.append(f"{case['id']} {plat}: empty; a clip, or 'not filmed: <why>'")
        return False
    if NOT_FILMED.match(v):
        return False
    if v.lower().startswith("not filmed"):
        out.append(f"{case['id']} {plat}: 'not filmed' needs its reason: 'not filmed: <why>'")
        return False
    p = rel(qa, v)
    if not os.path.exists(p):
        out.append(f"{case['id']} {plat}: clip {v} does not exist")
        return False
    if need_newer and os.path.getmtime(p) < need_newer:
        out.append(f"{case['id']} {plat}: clip is older than the commit it claims to show")
    if os.path.getsize(p) == 0:
        out.append(f"{case['id']} {plat}: clip {v} is empty")
        return False
    side = os.path.splitext(p)[0] + ".json"
    meta = json.load(open(side)) if os.path.exists(side) else {}
    if not meta.get("composed"):
        out.append(f"{case['id']} {plat}: no film.py record next to the clip ({os.path.basename(side)}); "
                   f"make it with `film.py compose`")
        return True
    if meta.get("sha256") and meta["sha256"] != sha256(p):
        out.append(f"{case['id']} {plat}: clip changed after film.py made it (sha256 differs)")
    sha = (qa.get("build") or {}).get("commit", "")
    if sha and not any(w in sha for w in re.findall(r"\b[0-9a-f]{7,40}\b", meta.get("build", ""))):
        out.append(f"{case['id']} {plat}: the clip's --build '{meta.get('build')}' does not name commit {sha[:7]}")
    if str(case.get("result", "")).lower() in PASSES and not str(meta.get("result", "")).lower().startswith("pass"):
        out.append(f"{case['id']} {plat}: qa.json says {case.get('result')}, the clip says {meta.get('result')}")
    dur = probe_seconds(p)
    if dur is not None and dur < 1:
        out.append(f"{case['id']} {plat}: clip is {dur:.1f}s long")
    return True


def sha256(p):
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def probe_seconds(p):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                           capture_output=True, text=True, timeout=20)
        return float(r.stdout.strip())
    except Exception:
        return None  # no ffprobe, or not a video ffprobe can read: size and the film.py record still checked


def check_cases(qa, out, stage):
    cases = qa.get("cases", [])
    ct = commit_time(qa)
    plats = qa.get("platforms", ["ios", "android"])
    if not cases:
        out.append("no cases")
    tickets = {t["id"]: t for t in qa.get("tickets", [])}
    filmed = {tid: set() for tid in tickets}
    for c in cases:
        for k in ("id", "kind", "shows", "expected", "result"):
            if not c.get(k):
                out.append(f"case {c.get('id', '?')}: '{k}' missing")
        tid = c.get("ticket") or (next(iter(tickets)) if len(tickets) == 1 else None)
        if c.get("kind") != "Machine":
            got = [p for p in plats if cell_ok(qa, c, p, out, ct)]
            if not got:
                out.append(f"{c.get('id')}: not filmed on any platform")
            if tid in filmed:
                filmed[tid].update(got)
        if str(c.get("result", "")).lower() not in PASSES:
            out.append(f"{c.get('id')}: result '{c.get('result')}'")
    for tid, t in tickets.items():
        kinds = {c.get("kind") for c in cases if (c.get("ticket") or tid) == tid}
        if t.get("kind") == "bug" and "Repro" not in kinds:
            out.append(f"{tid}: bug without a Repro case (the reported steps, filmed on the fixed build)")
        if stage == "ready":
            miss = [p for p in plats if p not in filmed.get(tid, set())]
            if miss and not t.get("platform_note"):
                out.append(f"{tid}: nothing filmed on {', '.join(miss)} and no platform_note saying why")
    if not [c for c in cases if c.get("kind") == "Smoke"]:
        out.append("no Smoke case (the app's main journey still works on this build)")


EDGE_MAX, REGRESSION_MAX, FILMED_MAX = 3, 2, 3


def check_budget(qa, out):
    """The case list is the writer's plan. A clip costs ~10 minutes of a device; anything a machine
    checks goes to proof. These checks stop a list from growing past what the ticket needs."""
    cases = qa.get("cases", [])
    tickets = {t["id"]: t for t in qa.get("tickets", [])}
    one = next(iter(tickets)) if len(tickets) == 1 else None
    for tid, t in tickets.items():
        mine = [c for c in cases if (c.get("ticket") or one) == tid]
        edge = [c for c in mine if c.get("kind") == "Edge"]
        reg = [c for c in mine if c.get("kind") == "Regression"]
        film = [c for c in mine if c.get("kind") not in ("Machine", "Smoke")]
        if len(edge) > EDGE_MAX:
            out.append(f"{tid}: {len(edge)} Edge cases, at most {EDGE_MAX}; move the rest to proof (kind Machine)")
        if len(reg) > REGRESSION_MAX:
            out.append(f"{tid}: {len(reg)} Regression cases, at most {REGRESSION_MAX} (one per other caller a user would notice)")
        if len(film) > FILMED_MAX and not t.get("film_reason"):
            out.append(f"{tid}: {len(film)} cases to film; more than {FILMED_MAX} needs tickets[].film_reason "
                       f"(why a machine test cannot check them)")
    for c in cases:
        k = c.get("kind")
        if k == "Edge" and not c.get("from_proof"):
            out.append(f"{c.get('id')}: Edge case without from_proof (the counterexample or technique that showed "
                       f"the risk); without one it belongs in proof, not on film")
        if k == "Regression" and not c.get("caller"):
            out.append(f"{c.get('id')}: Regression case without caller (the other caller of the shared code it covers)")
        if k == "Machine" and not c.get("covered_by"):
            out.append(f"{c.get('id')}: Machine case without covered_by (the test in proof.command that checks it)")


def next_steps(qa, out, stage):
    """The v2 order, from the state of qa.json, so a resumed session follows the file, not a summary."""
    pr, b = qa.get("proof") or {}, qa.get("build") or {}
    steps = []
    budget = [x for x in out if "Edge" in x or "Regression" in x or "film_reason" in x or "covered_by" in x]
    if budget:
        steps.append(f"writer: trim the case list ({len(budget)} budget issue(s) below)")
    log = rel(qa, pr.get("log", "proof.log"))
    if not os.path.exists(log) or any(x.startswith(("proof.log", "proof.command exited")) for x in out):
        steps.append("verifier: `verdict.py prove qa.json` at build.commit")
    if b.get("channel") == "local" and str((b.get("same_as") or {}).get("compare", "")).upper() != "SAME":
        steps.append("writer: build_compare.py <QA artifact> <local release build> must print SAME before any clip")
    left = [c.get("id") for c in qa.get("cases", []) if c.get("kind") != "Machine"
            and str(c.get("result", "")).lower() not in PASSES]
    if left:
        steps.append(f"verifier(s), one per area: film {len(left)} case(s): {' '.join(left)}; "
                     f"Machine cases take their result from proof.log")
    steps.append(f"the same verifier: `verdict.py record qa.json --stage merge`, then `--stage ready` "
                 f"(no separate gate round)")
    steps.append("after PASS ready: report.py html/comment (drafts), then " + publish_step(b))
    steps.append("after `shipped`: report.py publish, post the comment, move the ticket")
    return steps


def check_handoff(qa, out):
    b = qa.get("build", {})
    for k in ("version", "channel", "bundle", "commit") + (() if b.get("channel") == "local" else ("ref",)):
        if not b.get(k):
            out.append(f"build.{k} missing (QA asks which build has the fix)")
    if b.get("ships") not in ("ota", "binary", "deploy", "none"):
        out.append("build.ships missing: ota, binary, deploy or none (what QA gets); `verdict.py ships qa.json` reads the diff")
    elif b.get("base") and b.get("commit"):
        try:
            want, why = suggest_channel(b["base"], b["commit"], cwd=(qa.get("proof") or {}).get("cwd"))
        except Exception:
            want, why = None, []
        if want == "binary" and b["ships"] == "ota" and not b.get("ships_reason"):
            out.append(f"build.ships is ota but the diff needs a binary ({'; '.join(why)}); fix it or give build.ships_reason")
    if b.get("channel") == "local":
        # A local release build counts for Ready when it is the same build QA gets:
        # same commit, same env file, release config, same runtime as what ships.
        same = b.get("same_as") or {}
        for k in ("env", "runtime", "config"):
            if not same.get(k):
                out.append(f"build.same_as.{k} missing: a local build counts for Ready only when it is made like QA's "
                           f"(the CI env source, release config, the runtime QA's binary has)")
        if same.get("compare") and str(same["compare"]).upper() != "SAME":
            out.append(f"build.same_as.compare is {same['compare']}: build_compare.py found a difference from QA's artifact")
        if same.get("config") and str(same["config"]).lower() != "release":
            out.append("build.same_as.config is not release: debug and dev-server builds never count")
    if not qa.get("headline"):
        out.append("headline missing: one or two sentences on what is true now")
    for t in qa.get("tickets", []):
        if not t.get("fixed"):
            out.append(f"{t['id']}: 'fixed' missing: what in the ticket this change fixes")
        for n in t.get("not_fixed", []):
            if not TICKET.match(str(n.get("ticket", ""))) and not n.get("why"):
                out.append(f"{t['id']}: not fixed '{n.get('item')}' has no ticket and no why")
    for s in qa.get("side_defects", []):
        if not TICKET.match(str(s.get("ticket", ""))):
            out.append(f"side defect '{s.get('what')}' has no ticket id; create one before handoff")
    for q in qa.get("questions", []):
        if not q.get("owner"):
            out.append(f"question '{q.get('q', '')[:50]}' has no owner (a person's name)")
    for dep in qa.get("dependencies", []):
        if not dep.get("status"):
            out.append(f"dependency {dep.get('ticket')} without its status")
    q = qa.get("qa")
    if not isinstance(q, dict) or "hand_tests" not in q or "setup" not in q:
        out.append("qa.hand_tests and qa.setup must be present (empty list = QA only watches the videos)")
    else:
        for h in q["hand_tests"]:
            for k in ("id", "steps", "expected", "why"):
                if not h.get(k):
                    out.append(f"hand test {h.get('id', '?')}: '{k}' missing")
    for k in ("side_defects", "questions", "dependencies", "risks"):
        if k not in qa:
            out.append(f"'{k}' missing (an empty list says you looked)")
    if (qa.get("language") or config().get("language") or "en") == "en":
        bad = [s for s in strings({k: v for k, v in qa.items() if k not in ("tickets",)}) if VI.search(s)]
        if bad:
            out.append(f"{len(bad)} text field(s) are not English, e.g. '{bad[0][:60]}'")


def run_checks(qa, stage):
    out = []
    if not qa.get("tickets"):
        out.append("tickets missing")
    check_proof(qa, out)
    check_budget(qa, out)
    check_cases(qa, out, stage)
    if stage == "ready":
        check_handoff(qa, out)
    w, v = qa.get("writer", ""), qa.get("verifier", "")
    if not w:
        out.append("writer missing: the session or agent id that wrote the change")
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- verdict store
def vpath(sha):
    return os.path.join(DIR, sha + ".json")


def vload(sha):
    p = vpath(sha)
    return json.load(open(p)) if os.path.exists(p) else None


def vsave(sha, entry):
    os.makedirs(DIR, exist_ok=True)
    old = vload(sha)
    if old:
        entry["history"] = old.get("history", []) + [{k: v for k, v in old.items() if k != "history"}]
    json.dump(entry, open(vpath(sha), "w"), indent=1)
    print(vpath(sha))


def user_said(quote):
    q = " ".join(quote.split())
    cut = time.time() - 48 * 3600
    for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")):
        if os.path.getmtime(f) < cut:
            continue
        for line in open(f, errors="ignore"):
            if '"type":"user"' not in line.replace(" ", ""):
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            c = e.get("message", {}).get("content")
            texts = [c] if isinstance(c, str) else [b.get("text", "") for b in (c or [])
                                                    if isinstance(b, dict) and b.get("type") == "text"]
            if e.get("type") == "user" and not e.get("isMeta") and any(q in " ".join(t.split()) for t in texts):
                return f
    return None


def covers(entry, purpose, ticket):
    if not entry:
        return False
    for e in [entry] + entry.get("history", [])[::-1]:
        if e.get("verdict") not in ("PASS", "WAIVED"):
            continue
        if purpose == "resolve" and e.get("verdict") != "WAIVED":
            if e.get("stage") not in ("ready", "release"):
                continue
            if e.get("stage") == "ready" and not e.get("published"):
                continue
        if ticket and ticket.lstrip("#") not in [t.lstrip("#") for t in e.get("tickets", [])] and e.get("tickets"):
            continue
        return True
    return False


# A base run that dies loading the test (a helper the branch added and `files` forgot, a syntax error) is not
# the bug showing: without `expect`, these outputs make the base result "error", not "fail".
# Only signs that the test never ran. A bare SyntaxError or ENOENT is often the bug itself (JSON.parse(""),
# a missing file), so they are not here; jest wraps a real load failure in "Test suite failed to run" anyway.
LOAD_ERROR = re.compile(r"Test suite failed to run|Cannot find module|Module not found|ModuleNotFoundError|"
                        r"No tests found|command not found|can't open file|^ImportError", re.M)


def swap_marker(cwd):
    """The file that says this worktree holds base files from a `prove` that has not finished."""
    return os.path.join(git("rev-parse", "--absolute-git-dir", cwd=cwd), "wreckit-prove-swap.json")


def pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, TypeError):
        return False


def put_back(top, sha, paths):
    """Return the swapped files, and only them, to their state at `sha`; anything else in the tree is left
    alone. Afterwards those paths must show no change, or the run stops (marker kept, so the next prove retries)."""
    paths = list(paths)
    if not paths:
        return
    tracked = set(git("ls-tree", "-r", "--name-only", sha, "--", *paths, cwd=top).split("\n"))
    for p in paths:
        if p in tracked:
            git("checkout", sha, "--", p, cwd=top)
        else:  # the base had it, the branch deleted it: drop it again
            git("rm", "-q", "--cached", "--ignore-unmatch", "--", p, cwd=top)
            try:
                os.remove(os.path.join(top, p))
            except FileNotFoundError:
                pass
    left = git("status", "--porcelain", "--no-renames", "--untracked-files=all", "--", *paths, cwd=top)
    if left:
        sys.exit(f"prove: these swapped files did not come back to {sha[:10]}; check them by hand:\n{left}")


def recover_swap(cwd):
    """A prove killed mid-swap (SIGKILL, a stopped agent, a reboot) leaves base files in the tree. Put HEAD
    back before anything else reads it. Returns a message, or None when there was nothing to do."""
    m = swap_marker(cwd)
    if not os.path.exists(m):
        return None
    try:
        st = json.load(open(m))
    except Exception:
        st = {}
    if st.get("pid") and st["pid"] != os.getpid() and pid_alive(st["pid"]):
        sys.exit(f"prove: another prove (pid {st['pid']}) is swapping files in this worktree; wait for it")
    top = git("rev-parse", "--show-toplevel", cwd=cwd)
    sha, paths = st.get("sha"), st.get("paths")
    manual = (f"Restore by hand: `git checkout {str(sha or '<sha>')[:12]} -- <the swapped files>` (a file the branch "
              f"added comes back the same way), keep your own edits, then delete {m}")
    if not sha or paths is None:
        sys.exit(f"prove: {m} is from an interrupted prove but does not list the files it swapped. {manual}")
    head = git("rev-parse", "HEAD", cwd=top)
    if head != sha:
        sys.exit(f"prove: an interrupted prove swapped files at {sha[:10]}, but HEAD is now {head[:10]} (a commit was "
                 f"made on top of base files?). Nothing touched. {manual}")
    raw = subprocess.check_output(["git", "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames"], cwd=top, text=True)
    dirty = {e[3:] for e in raw.split("\0") if len(e) > 3}
    other = sorted(dirty - set(paths))
    if other:
        sys.exit(f"prove: an interrupted prove left base files in this tree, and these other files changed since: "
                 f"{other[:10]}. Nothing touched, so that work is not lost. Commit or stash it, then prove again. {manual}")
    put_back(top, sha, paths)
    os.remove(m)
    return f"put back {len(paths)} file(s) at {sha[:10]} after an interrupted prove (started {st.get('at', '?')})"


def repro_on_base(qa, pr, cwd, sha):
    """Run every repro command at head, then with the fix taken out: each file the branch changed since
    build.base (or only the repro's `fix_files`), except the repro's own test files, goes back to its base
    version (a file the branch added is removed). The tree is reset to HEAD afterwards; it was clean before,
    so nothing of the user's is lost. A marker in the git dir records the swap, so a prove killed before its
    `finally` is undone by the next prove (and the gate reports it); never build in this worktree meanwhile."""
    base = (qa.get("build") or {}).get("base")
    reps = [x for x in pr.get("repro", []) if x.get("command") and x.get("files")]
    if not reps:
        return [], True
    if not base:
        return ["---- repro\nbuild.base missing: cannot run repro on base\n"], False
    top = git("rev-parse", "--show-toplevel", cwd=cwd)
    rel_cwd = os.path.relpath(os.path.realpath(cwd), os.path.realpath(top))
    changes = [l.split("\t", 1) for l in git("diff", "--name-status", "--no-renames", base, sha, cwd=top).splitlines()]
    lines, ok = [], True

    import tempfile
    # Caches keyed on mtime and size (Python .pyc, make, tsc incremental) would serve the head build to the base
    # run, or the other way round, when a swap lands in the same second with the same size. Each swap moves the
    # files' mtime forward, and Python gets a cache of its own for these runs.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": tempfile.mkdtemp(prefix="prove-pyc-")}
    bump = [0.0]

    def touch(paths):
        bump[0] = max(bump[0], time.time()) + 2
        for p in paths:
            f = os.path.join(top, p)
            if os.path.exists(f):
                os.utime(f, (bump[0], bump[0]))

    def run(cmd):
        r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, env=env)
        return r.returncode, (r.stdout + r.stderr)[-20000:]

    norm = lambda fs: {os.path.normpath(os.path.join(rel_cwd, f)) for f in fs} | set(fs)
    marker = swap_marker(cwd)
    for x in reps:
        keep = norm(x["files"])
        only = norm(x.get("fix_files") or [])
        swap = [(st, p) for st, p in changes if p not in keep and (not only or p in only)]
        missing = sorted(f for f in (x.get("fix_files") or []) if not ({os.path.normpath(os.path.join(rel_cwd, f)), f}
                                                                       & {p for st, p in changes}))
        if missing:
            ok = False
            lines.append(f"repro\terror\t-\t{x['command']}\n")
            lines.append(f"---- repro {x.get('test', '')}: fix_files not changed since build.base: {missing}\n")
            continue
        hc, hout = run(x["command"])
        try:
            json.dump({"sha": sha, "pid": os.getpid(), "at": time.strftime("%FT%T"), "paths": [p for st, p in swap]},
                      open(marker, "w"))
            for st, path in swap:
                if st.startswith("A"):
                    git("rm", "-q", "--cached", "--", path, cwd=top)
                    try:
                        os.remove(os.path.join(top, path))
                    except FileNotFoundError:
                        pass
                else:
                    git("checkout", base, "--", path, cwd=top)
            touch(p for st, p in swap)
            bc, bout = run(x["command"])
        finally:
            # only the swapped files: an edit someone made elsewhere in the tree during the run stays
            put_back(top, sha, [p for st, p in swap])
            touch(p for st, p in swap)
            if os.path.exists(marker):
                os.remove(marker)
        want = x.get("expect")
        if bc == 0:
            b = "pass"
        elif want:
            b = "fail" if re.search(want, bout) else "error"
        else:
            b = "error" if LOAD_ERROR.search(bout) else "fail"
        h = "pass" if hc == 0 else "fail"
        ok &= (b, h) == ("fail", "pass")
        lines.append(f"repro\t{b}\t{h}\t{x['command']}\n")
        lines.append(f"---- repro {x.get('test', '')} on base (exit {bc})\n{bout}\n---- on head (exit {hc})\n{hout}\n")
    return lines, ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("prove"); s.add_argument("qa")
    s = sub.add_parser("status"); s.add_argument("qa"); s.add_argument("--stage", default="ready")
    s = sub.add_parser("record"); s.add_argument("qa"); s.add_argument("--stage", required=True, choices=["merge", "ready"])
    s.add_argument("--verifier", required=True)
    s = sub.add_parser("check"); s.add_argument("sha"); s.add_argument("--for", dest="purpose", default="merge",
                                                                          choices=["merge", "resolve"])
    s.add_argument("--ticket", default="")
    s = sub.add_parser("waive"); s.add_argument("sha"); s.add_argument("--quote", required=True)
    s.add_argument("--ticket", action="append", default=[])
    s = sub.add_parser("ships"); s.add_argument("qa")
    s = sub.add_parser("shipped"); s.add_argument("qa"); s.add_argument("--ref", default="")
    s.add_argument("--quote", default="")
    argv = sys.argv[1:]
    cut = argv.index("--") if "--" in argv else len(argv)  # what follows -- goes to artifact_check.py as is
    a = ap.parse_args(argv[:cut])
    a.check_args = argv[cut + 1:]

    if a.cmd == "ships":
        qa = load_qa(a.qa)
        b = qa.get("build") or {}
        want, why = suggest_channel(b["base"], b["commit"], cwd=(qa.get("proof") or {}).get("cwd"))
        print(want + "\n" + "\n".join(f"- {w}" for w in why))
        return

    if a.cmd == "shipped":
        qa = load_qa(a.qa)
        b = qa.get("build") or {}
        sha = full_sha(b.get("commit", ""), cwd=(qa.get("proof") or {}).get("cwd"))
        e = vload(sha)
        if not e or e.get("verdict") != "PASS" or e.get("stage") != "ready":
            sys.exit(f"no ready PASS for {sha[:10]}: `shipped` only marks a verified build as out")
        rest = [x for x in a.check_args if x != "--"]
        if rest:
            chk = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "wreck-it", "scripts", "artifact_check.py")
            r = subprocess.run(["python3", os.path.realpath(chk)] + rest, capture_output=True, text=True)
            print(r.stdout.strip() + ("\n" + r.stderr.strip() if r.stderr.strip() else ""))
            if r.returncode:
                sys.exit("artifact_check failed: what QA would install is not the build that was verified")
            pub = {"how": "artifact_check", "args": rest, "result": r.stdout.strip()[-2000:]}
        elif a.ref == "none" and b.get("ships") == "none":
            pub = {"how": "nothing to ship"}
        elif a.ref and a.quote:
            if not user_said(a.quote):
                sys.exit("that quote is not in any message the user typed in the last 48h")
            pub = {"how": "user", "ref": a.ref, "quote": a.quote}
        else:
            sys.exit("give artifact_check arguments after --, or --ref <build> --quote \"<the user's words saying it is out>\"")
        pub["at"] = time.strftime("%FT%TZ", time.gmtime())
        e["published"] = e.get("published", []) + [pub]
        json.dump(e, open(vpath(sha), "w"), indent=1)
        print(f"published recorded for {sha[:10]}: the ticket can move (check --for resolve)")
        return

    if a.cmd == "prove":
        qa = load_qa(a.qa)
        pr = qa.get("proof", {})
        cwd = pr.get("cwd") or os.getcwd()
        import signal
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):  # run the `finally` that puts HEAD back
            signal.signal(sig, lambda n, f: sys.exit(128 + n))
        msg = recover_swap(cwd)
        if msg:
            print("prove: " + msg)
        sha = git("rev-parse", "HEAD", cwd=cwd)
        dirty = git("status", "--porcelain", cwd=cwd)  # untracked counts: a test that is not committed proves nothing
        log = rel(qa, pr.get("log", "proof.log"))
        if dirty:
            with open(log, "w") as f:
                f.write(f"sha={sha}\nexit=2\ndirty=yes\n---- git status\n{dirty}\n")
            sys.exit(f"{log}: DIRTY tree at {sha[:10]}, nothing run. Commit (or gitignore) these first:\n{dirty}")
        t = time.time()
        r = subprocess.run(pr["command"], shell=True, cwd=cwd, capture_output=True, text=True)
        lines, rep_ok = repro_on_base(qa, pr, cwd, sha)
        with open(log, "w") as f:
            f.write(f"sha={sha}\nexit={r.returncode}\ndirty=no\nseconds={time.time() - t:.0f}\n"
                    f"command={pr['command']}\n" + "".join(l for l in lines if l.startswith("repro\t")) +
                    f"---- stdout\n{r.stdout[-200000:]}\n---- stderr\n{r.stderr[-50000:]}\n" +
                    "".join(l for l in lines if not l.startswith("repro\t")))
        print(f"{log}: exit {r.returncode} at {sha[:10]}" +
              "".join(f"\n  {l.split(chr(9))[3].strip()}: base {l.split(chr(9))[1]}, head {l.split(chr(9))[2]}"
                      for l in lines if l.startswith("repro\t")))
        sys.exit(r.returncode or (0 if rep_ok else 3))

    if a.cmd == "status":
        qa = load_qa(a.qa)
        out = run_checks(qa, a.stage)
        if out:
            print("Next (v2 order):")
            print("\n".join(f"{i}. {x}" for i, x in enumerate(next_steps(qa, out, a.stage), 1)))
            print("Missing:")
        print("\n".join(f"- {x}" for x in out) or f"nothing missing for stage {a.stage}")
        sys.exit(1 if out else 0)

    if a.cmd == "record":
        qa = load_qa(a.qa)
        qa["verifier"] = a.verifier
        out = run_checks(qa, a.stage)
        if a.verifier == qa.get("writer"):
            out.append("the verifier is the writer: a fresh agent that did not write the change must record")
        sha = qa.get("build", {}).get("commit", "")
        sha = full_sha(sha, cwd=qa.get("proof", {}).get("cwd")) if sha else ""
        if not sha:
            sys.exit("build.commit missing")
        entry = {"verdict": "ISSUES" if out else "PASS", "stage": a.stage, "sha": sha,
                 "tickets": [t["id"] for t in qa.get("tickets", [])], "qa": os.path.abspath(a.qa),
                 "verifier": a.verifier, "writer": qa.get("writer"), "issues": out, "at": time.strftime("%FT%TZ", time.gmtime())}
        vsave(sha, entry)
        print("\n".join(f"- {x}" for x in out) or f"PASS ({a.stage})" +
              (f"\nNext: {publish_step(qa.get('build') or {})}" if a.stage == "ready" else ""))
        sys.exit(1 if out else 0)

    if a.cmd == "check":
        sha = full_sha(a.sha)
        if covers(vload(sha), a.purpose, a.ticket):
            print(f"PASS {sha[:10]} for {a.purpose}")
            return
        # an ancestor's PASS still counts when everything since it is outside the files the fix touched
        for p in glob.glob(os.path.join(DIR, "*.json")):
            e = json.load(open(p))
            old = e.get("sha", os.path.basename(p)[:-5])
            if old == sha or not covers(e, a.purpose, a.ticket):
                continue
            try:
                subprocess.check_call(["git", "merge-base", "--is-ancestor", old, sha], stderr=subprocess.DEVNULL)
            except Exception:
                continue
            qa_files = set()
            try:
                qa = load_qa(e["qa"])
                base = qa.get("build", {}).get("base")
                if base:
                    qa_files = set(git("diff", "--name-only", base, old).split())
            except Exception:
                pass
            since = set(git("diff", "--name-only", old, sha).split())
            if qa_files and not (since & qa_files):
                print(f"PASS via {old[:10]}: nothing since then touches the {len(qa_files)} files of the fix")
                return
        print(f"no PASS for {sha[:10]} ({a.purpose}{', ' + a.ticket if a.ticket else ''})")
        sys.exit(1)

    if a.cmd == "waive":
        sha = full_sha(a.sha)
        if not user_said(a.quote):
            sys.exit("that quote is not in any message the user typed in the last 48h; only the user can waive")
        vsave(sha, {"verdict": "WAIVED", "stage": "waived", "sha": sha, "tickets": a.ticket, "quote": a.quote,
                    "at": time.strftime("%FT%TZ", time.gmtime())})


if __name__ == "__main__":
    main()
