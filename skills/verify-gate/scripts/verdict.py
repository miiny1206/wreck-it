#!/usr/bin/env python3
"""The gate. Reads qa.json (the one file a wreck-it run fills), checks it like a script, not like a
reviewer, and records a verdict per commit that merge and ticket hooks can ask about.

  verdict.py prove  <qa.json>                        in a throwaway worktree of build.commit: proof.setup, proof.command,
                                                     each repro on head and on base; writes proof.log
  verdict.py status <qa.json> [--stage merge|ready]  next steps in v2 order, then what is missing; never records
  verdict.py record <qa.json> --stage merge|ready --verifier <agent id>   check, then record PASS or ISSUES
  verdict.py check  <sha> [--for merge|resolve] [--ticket APP-1]            exit 0 if a PASS covers it
  verdict.py waive  <sha> --quote "<the user's own words>" [--ticket APP-1] the user, and only the user, skips it
  verdict.py ships   <qa.json> [--write]             what QA gets from this diff: ota, binary or deploy; with a
                                                     `fingerprint` in config.json it compares the runtime fingerprint
                                                     of base and head (--write stores it in build.fingerprint)
  verdict.py shipped <qa.json> -- ota --url .. --runtime .. --platform ios [--channel ..]   after the publish:
  verdict.py shipped <qa.json> -- binary <ipa|apk> [--version ..] [--build ..]            artifact_check.py reads
  verdict.py shipped <qa.json> --ref "TestFlight 6.2.8 (27)" --quote "<the user's words>"  the artifact, or the
                                                                       user says it is out; no refilm either way

Stage merge: proof at the SHA, repro red on base for bugs, every case shown on a release build of the SHA
or marked "not filmed: <why>", and what a reviewer of the merge request asks for: `changes` (root cause, fix,
behaviour change), each risk with severity, mitigation and evidence, and no skipped test in a changed test file
without a reason (`report.py mr` writes the description from them). Stage ready: the same cases on the build QA gets (with `ota_first` the
OTA, else a local release build of the SHA), plus the handoff (the 7 questions QA used to ask back). Moving the ticket (check --for
resolve) needs that ready PASS plus `shipped`: the OTA or binary QA installs is out and is the same build.
Team rules from ~/.config/wreck-it/config.json, all optional: `evidence: grid` (a screenshot grid per case;
a video only with `video_reason`), `video_max_seconds`, `levels` (check levels and their checklist),
`ready_limit` (tickets waiting for QA), `ota_first` (a JS fix is published as an OTA before the evidence is
shot on it), `fingerprint` (the command that decides OTA or binary).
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
SHA = re.compile(r"^[0-9a-f]{7,40}$")
TICKET = re.compile(r"^#?[A-Za-z][A-Za-z0-9]*-\d+$|^#?\d+$")
TECHNIQUES = {"example", "property", "model", "fuzz", "metamorphic", "golden", "contract", "simulation",
              "mutation", "chaos", "shadow", "differential", "load", "authz"}
# A fixed wait in a proof test: it hides races on a fast machine and flakes on a slow one. Time goes through a
# fake clock or a scheduler (fc.scheduler, jest fake timers, testing/synctest) instead. sleep(0) only yields.
SLEEP = re.compile(r"\b[sS]leep\s*\((?!\s*0\s*\))|\bwaitForTimeout\s*\(|\bcy\.wait\s*\(\s*\d|\.pause\s*\(\s*\d"
                   r"|new\s+Promise\s*(<[^>]*>)?\s*\(\s*(function\s*)?(\(\s*[\w\s,]*\)|\w+)\s*(=>)?\s*\{?\s*setTimeout\s*\("
                   r"|\bawait\s+setTimeout\s*\(|<-\s*time\.After\s*\(")
HASH_COMMENT = (".py", ".rb", ".sh", ".bash", ".yml", ".yaml")
SYNCTEST = re.compile(r'^\s*(import\s+)?(\w+\s+)?"testing/synctest"', re.M)
AUTHZ_COUNTS = {"routes": "the number of routes in the matrix",
                "denied": "the number of forbidden cells asserted as 401/403/404 with no payload"}
# A test that does not run, or hides the others in its file. The suite stays green, so a reviewer has to be told.
SKIPPED = re.compile(r"\b(?:it|test|describe|suite|context)(?:\.\w+)*\.(?:skip|skipIf|runIf|todo|fixme|only)\b"
                     r"|\b(?:xit|xtest|xdescribe|fit|fdescribe)\s*\(|\bpytest\.(?:mark\.)?(?:skip|skipif|xfail)\b"
                     r"|@(?:unittest\.)?skip(?:If|Unless)?\b|\bself\.skipTest\s*\(|\b[tb]\.Skip(?:f|Now)?\s*\("
                     r"|@(?:Disabled|Ignore)\b|#\[ignore\b")
TEST_FILE = re.compile(r"(^|/)(__tests__|tests?|e2e|specs?)/.*\.(?:[cm]?[jt]sx?|py|go|rb|java|kt|swift|rs)$"
                       r"|[._-](?:test|spec)\.\w+$|(^|/)test_[^/]*\.py$|_test\.(?:go|py|rb)$|Tests?\.(?:java|kt|swift)$")
SEVERITIES = ("low", "medium", "high")
TOOLS = ("node", "bun", "npm", "pnpm", "yarn", "deno", "python3", "uv", "go", "cargo", "java", "ruby", "swift")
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
    qa["_path"] = os.path.abspath(path)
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


def proved_at(qa):
    """When the passing `prove` finished, or 0. Shots may be older than this: what counts is that proof and shots
    are of the same commit. A fix makes a new commit, and the shots of the old one are refused by their age."""
    log = rel(qa, (qa.get("proof") or {}).get("log", "proof.log"))
    try:
        m = re.search(r"^proved_at=(\d+)", open(log, errors="ignore").read(4000), re.M)
    except OSError:
        return 0
    return int(m.group(1)) if m else 0


def proof_gap(qa):
    """Why the proof does not stand for build.commit yet, or None."""
    pr = qa.get("proof") or {}
    log = rel(qa, pr.get("log", "proof.log"))
    if not os.path.exists(log):
        return "`prove` has not run"
    head = open(log, errors="ignore").read(4000)
    m = re.search(r"^sha=(\w+)", head, re.M)
    want = (qa.get("build") or {}).get("commit", "")
    try:
        want = full_sha(want, cwd=pr.get("cwd")) if want else ""
    except (Exception, SystemExit):
        pass
    if not m or (want and not m.group(1).startswith(want) and not want.startswith(m.group(1))):
        return f"`prove` ran at {m.group(1)[:10] if m else '?'}, build.commit is {want[:10]}"
    if not re.search(r"^exit=0$", head, re.M) or not proved_at(qa):
        return "`prove` failed at this commit"
    if any(r != ("fail", "pass") for r in repro_runs(log).values()):
        return "a repro test is not red on base and green on the fix"
    return None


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
    names = git("diff", "--name-only", base, head, cwd=cwd).splitlines()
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
    if ships == "ota" and is_ota_first(b):
        return ("the OTA is out already (recorded by `shipped` before the evidence): report.py publish, post the "
                "comment and move the ticket now")
    if ships == "ota":
        return (("publish the OTA (config ota_publish: auto)" if config().get("ota_publish") == "auto" else
                 "publish the OTA only if the user already said so for this run, else ask") + "; then "
                "`verdict.py shipped qa.json -- ota --url <manifest> --runtime <rt> --platform <p> --channel <ch>`")
    if ships == "deploy":
        return "deploy to QA's env (ask first), then `verdict.py shipped qa.json --ref <deploy id> --quote \"<user's words>\"`"
    if ships == "none":
        return "nothing to publish: `verdict.py shipped qa.json --ref none`"
    return "set build.ships (`verdict.py ships qa.json`)"


CONFIG_DIR = "~/.config/wreck-it"


def config():
    try:
        return json.load(open(os.path.expanduser(CONFIG_DIR + "/config.json")))
    except Exception:
        return {}


def levels():
    """The team's check levels: `levels` in config.json, inline or a file name next to it. Without one there
    are no levels and no checklist, as before."""
    lv = config().get("levels")
    if isinstance(lv, str):
        p = os.path.expanduser(lv if os.path.isabs(os.path.expanduser(lv)) else os.path.join(CONFIG_DIR, lv))
        try:
            lv = json.load(open(p))
        except Exception as e:
            sys.exit(f"config.json levels: cannot read {p}: {e}")
    return lv or None


def evidence_mode():
    return str(config().get("evidence", "clip")).lower()


def is_ota_first(b):
    return bool(config().get("ota_first")) and b.get("ships") == "ota"


def pending_path(sha):
    return os.path.join(DIR, sha + ".pending.json")


def pending_publish(sha, qa_path):
    """What `shipped` recorded before the ready PASS (ota_first: the OTA is out before the evidence is shot)."""
    try:
        return json.load(open(pending_path(sha))).get(os.path.realpath(qa_path))
    except Exception:
        return None


# ---------------------------------------------------------------- checks
def check_proof(qa, out):
    pr = qa.get("proof") or {}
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
        if not re.search(r"^isolated=worktree", head, re.M):
            out.append("proof.log is from an old prove that ran in your tree; run `verdict.py prove` again")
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
            out.append(f"{t['id']}: no machine technique recorded ({'/'.join(sorted(TECHNIQUES - {'example'}))}), "
                       f"and no proof.techniques_none reason")
        for x in techs:
            if x.get("name") not in TECHNIQUES:
                out.append(f"proof technique '{x.get('name')}' is not one of {sorted(TECHNIQUES)}")
            if x.get("name") in ("property", "model", "fuzz", "simulation", "differential") and not x.get("runs"):
                out.append(f"{t['id']}: {x.get('name')} test without a run count (runs)")
            if x.get("name") == "differential" and not x.get("against"):
                out.append(f"{t['id']}: differential test without 'against' (the other implementation: base commit, "
                           f"old service, server-side calculation)")
            if x.get("name") == "authz":
                out.extend(authz_issues(t["id"], x))
            if not str(x.get("result", "")).lower().startswith(("pass", "fixed")):
                out.append(f"{t['id']}: {x.get('name')} result is '{x.get('result')}'")
    mu = pr.get("mutation")
    if mu and mu.get("survivors_unexplained"):
        out.append(f"mutation: {mu['survivors_unexplained']} survivors neither killed nor explained")
    check_sleeps(qa, out)
    check_authz_needed(qa, out)


def authz_issues(tid, x):
    """An authz matrix is roles x routes with denied cells asserted on the server's answer. Routes come from the
    router (every registered route), not from the API docs: an undocumented route is where the hole is."""
    out = []
    roles = x.get("roles") or []
    if not isinstance(roles, list) or len(roles) < 2:
        out.append(f"{tid}: authz needs 'roles': at least two actors (e.g. anon, user of tenant A, user of tenant B)")
    for k, what in AUTHZ_COUNTS.items():
        if type(x.get(k)) is not int or x[k] < 1:
            out.append(f"{tid}: authz needs '{k}': {what}")
    if not str(x.get("routes_from", "")).strip():
        out.append(f"{tid}: authz needs 'routes_from': where the routes were enumerated (the router, not the docs)")
    return out


def authz_counts(qa, x):
    """An authz technique that clears authz_paths: complete, passing, and for a ticket of this run."""
    ids = {t.get("id") for t in qa.get("tickets", [])}
    tickets = x.get("tickets", list(ids))
    return (x.get("name") == "authz" and isinstance(tickets, list)
            and bool({t for t in tickets if isinstance(t, str)} & ids)
            and not authz_issues("", x) and str(x.get("result", "")).lower().startswith("pass"))


def proof_files(qa):
    """Test files the proof names: repro files plus any technique's files. Returns (files, shape issues)."""
    pr = qa.get("proof") or {}
    files, bad = [], []
    for x in (pr.get("repro") or []) + (pr.get("techniques") or []):
        fs = x.get("files") or []
        if not isinstance(fs, list) or not all(isinstance(f, str) for f in fs):
            bad.append(f"proof: 'files' of {x.get('test') or x.get('name')} must be a list of paths")
            continue
        files += fs
    return list(dict.fromkeys(files)), bad


def check_sleeps(qa, out):
    """Read every proof test file at build.commit and reject a fixed wait. A Go file in a synctest bubble is
    skipped: there time.Sleep moves the fake clock."""
    pr = qa.get("proof") or {}
    sha = (qa.get("build") or {}).get("commit")
    allowed = pr.get("sleep_allowed") or {}
    if not isinstance(allowed, dict):
        out.append("proof.sleep_allowed must map a test file to why it may wait a fixed time")
        allowed = {}
    files, bad = proof_files(qa)
    out.extend(bad)
    if not (sha and files):
        return
    cwd = os.path.realpath(pr.get("cwd") or os.getcwd())
    try:
        top = git("rev-parse", "--show-toplevel", cwd=cwd)
    except (Exception, SystemExit):
        out.append(f"proof test files can not be read: {cwd} is not inside a git checkout (proof.cwd)")
        return
    for f in files:
        if str(allowed.get(f, "")).strip():
            continue
        # like prove: a file is named from proof.cwd or from the repo root
        for path in dict.fromkeys((os.path.relpath(os.path.join(cwd, f), top), os.path.normpath(f))):
            r = subprocess.run(["git", "show", f"{sha}:{path}"], cwd=top, capture_output=True, text=True)
            if not r.returncode:
                break
        else:
            out.append(f"proof file {f} is not in build.commit {sha[:10]} (a path from proof.cwd or the repo root)")
            continue
        if f.endswith(".go") and SYNCTEST.search(r.stdout):
            continue
        comment = ("#",) if f.endswith(HASH_COMMENT) else ("//", "/*", "* ")
        for n, line in enumerate(r.stdout.splitlines(), 1):
            m = not line.lstrip().startswith(comment) and SLEEP.search(line)
            if m:
                out.append(f"{f}:{n} waits a fixed time ({m.group(0).strip()}): drive time with a fake clock or a "
                           f"scheduler (fc.scheduler, fake timers, synctest), or give proof.sleep_allowed['{f}'] a reason")
                break


def check_authz_needed(qa, out):
    """config.json authz_paths (a regex): a diff that touches a matching non-test file (routes, handlers,
    policies of a multi-tenant API) needs an authz matrix in proof.techniques, or proof.authz_none with why."""
    rx = config().get("authz_paths")
    pr = qa.get("proof") or {}
    if not rx or any(authz_counts(qa, x) for x in pr.get("techniques") or []) \
            or str(pr.get("authz_none", "")).strip():
        return
    try:
        rx = re.compile(rx)
    except (re.error, TypeError):
        out.append(f"config.json authz_paths is not a valid regex: {rx!r}")
        return
    b = qa.get("build") or {}
    try:
        files = git("diff", "--name-only", b["base"], b["commit"], cwd=pr.get("cwd")).splitlines()
    except (Exception, SystemExit):
        out.append("authz_paths is set but the diff build.base..build.commit can not be read (build.base, "
                   "build.commit, proof.cwd)")
        return
    hit = [f for f in files if rx.search(f) and not TESTISH.search(f)]
    if hit:
        out.append(f"the diff touches {hit[:4]} (config authz_paths): add a passing authz technique for a ticket "
                   f"(roles x routes from the router, denied cells asserted) or proof.authz_none with why")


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
    bad = build_named(qa, meta.get("build", ""), case)
    if bad:
        out.append(f"{case['id']} {plat}: the clip's --build '{meta.get('build')}' {bad}")
    if str(case.get("result", "")).lower() in PASSES and not str(meta.get("result", "")).lower().startswith("pass"):
        out.append(f"{case['id']} {plat}: qa.json says {case.get('result')}, the clip says {meta.get('result')}")
    dur = probe_seconds(p)
    if dur is not None and dur < 1:
        out.append(f"{case['id']} {plat}: clip is {dur:.1f}s long")
    cap = config().get("video_max_seconds")
    # the larger of what film.py wrote and what ffprobe reads: the record is a file anyone can edit
    known = [x for x in (meta.get("seconds"), None if dur is None else dur - END_CARD_S) if x is not None]
    raw = max(known) if known else None
    if cap and raw is None:
        out.append(f"{case['id']} {plat}: cannot tell the video's length (no ffprobe, no seconds in its film.py "
                   f"record): at most {cap}s")
    elif cap and raw > float(cap) + 0.5:
        out.append(f"{case['id']} {plat}: video is {raw:.0f}s, at most {cap}s: one point per video; "
                   f"show the rest in the screenshot grid")
    return True


END_CARD_S = 4.0  # film.py adds a result card of this length after the recording


def build_named(qa, text, case=None):
    """Evidence names the build it was shot on: the commit always, and the OTA update id when QA gets an OTA
    that is already out. A case with `no_ota` (why: a regression case on another app the OTA does not reach)
    names only the commit. Returns what is wrong, or None."""
    b = qa.get("build") or {}
    sha = b.get("commit", "")
    if sha and not any(w in sha for w in re.findall(r"\b[0-9a-f]{7,40}\b", text or "")):
        return f"does not name commit {sha[:7]}"
    if is_ota_first(b) and b.get("channel") == "ota" and not str((case or {}).get("no_ota", "")).strip():
        for ref in ota_refs(b).values():
            if not names_ref(ref, text):
                return f"does not name the OTA {ref} (build.ref, or its first 6+ characters) it was shot on"
    return None


def ota_refs(b):
    """build.ref as {platform: update id}. An OTA group holds one update per platform, so `ref` may be an object
    ({"ios": "<id>", "android": "<id>"}); a string is the one update for every platform ("*")."""
    r = b.get("ref")
    if isinstance(r, dict):
        return {k: v for k, v in r.items() if v}
    return {"*": r} if r else {}


def names_ref(ref, text):
    """The text names the update: its whole id, or a prefix of 6 or more characters (`OTA 1a2b3c`)."""
    return ref in (text or "") or any(len(w) >= 6 and ref.startswith(w) for w in re.findall(r"[\w-]+", text or ""))


def grid_ok(qa, case, out, need_newer):
    """A screenshot grid made by `grid.py compose`: its record holds the page's sha256, the build, the result
    and the platforms its shots cover. Returns those platforms."""
    v = case.get("grid", "")
    p = rel(qa, v)
    if not os.path.exists(p):
        out.append(f"{case['id']}: grid record {v} does not exist; make it with `grid.py compose`")
        return set()
    try:
        meta = json.load(open(p))
    except Exception:
        meta = {}
    if not meta.get("composed") or not meta.get("page"):
        out.append(f"{case['id']}: {v} is not a grid.py record (point `grid` at the .json grid.py wrote)")
        return set()
    page = os.path.join(os.path.dirname(p), meta["page"])
    if not os.path.exists(page) or os.path.getsize(page) == 0:
        out.append(f"{case['id']}: grid page {meta['page']} is missing or empty")
        return set()
    if meta.get("sha256") != sha256(page):
        out.append(f"{case['id']}: grid page changed after grid.py made it (sha256 differs)")
    m = re.search(r'<script type="application/json" id="grid-record">(.*?)</script>', open(page, errors="ignore").read(), re.S)
    try:
        inner = json.loads(m.group(1).replace("<\\/", "</")) if m else None
    except ValueError:
        inner = None
    if inner is None:
        out.append(f"{case['id']}: grid page has no record inside it: compose it with this grid.py")
        inner = {}
    for k in GRID_FIELDS:
        if inner and inner.get(k) != meta.get(k):
            out.append(f"{case['id']}: grid record field '{k}' differs from the page grid.py made "
                       f"({meta.get(k)!r} vs {inner.get(k)!r})")
    if need_newer and os.path.getmtime(page) < need_newer:
        out.append(f"{case['id']}: grid is older than the commit it claims to show")
    if meta.get("case") and meta["case"] != case.get("id"):
        out.append(f"{case['id']}: {v} is the grid of {meta['case']}: each case has its own grid")
    if need_newer and meta.get("shots") and (not meta.get("first_shot") or meta["first_shot"] < need_newer):
        out.append(f"{case['id']}: grid holds screenshots taken before the commit it claims to show: "
                   f"`grid.py reset`, then shoot again on the build")
    bad = build_named(qa, meta.get("build", ""), case)
    if bad:
        out.append(f"{case['id']}: the grid's --build '{meta.get('build')}' {bad}")
    if not meta.get("shots"):
        out.append(f"{case['id']}: grid has no screenshots")
    if str(case.get("result", "")).lower() in PASSES and not str(meta.get("result", "")).lower().startswith("pass"):
        out.append(f"{case['id']}: qa.json says {case.get('result')}, the grid says {meta.get('result')}")
    return set(meta.get("platforms") or [])


GRID_FIELDS = ("case", "build", "result", "platforms", "shots", "first_shot", "failed")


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


def level_spec(lv, level):
    return (lv or {}).get("levels", {}).get(level) if level else None


def ticket_level_spec(lv, ticket):
    return level_spec(lv, (ticket or {}).get("level")) or {}


def changed_test_files(qa):
    """(test files the diff adds or changes, named from the repo root; why the diff could not be read, or "")."""
    b, cwd = qa.get("build") or {}, (qa.get("proof") or {}).get("cwd")
    if not b.get("commit") or not b.get("base"):
        return [], "build.base and build.commit are needed"
    try:
        files = git("diff", "--name-only", "--diff-filter=d", b["base"], b["commit"], cwd=cwd).splitlines()
    except (Exception, SystemExit):
        return [], "the diff build.base..build.commit can not be read (proof.cwd)"
    return [f for f in files if TEST_FILE.search(f)], ""


def skipped_tests(qa):
    """([(file, line, marker)] of each skipped, todo or `only` test in a test file the diff touches; diff error)."""
    files, err = changed_test_files(qa)
    cwd, sha, hits = (qa.get("proof") or {}).get("cwd"), (qa.get("build") or {}).get("commit"), []
    for f in files:
        r = subprocess.run(["git", "show", f"{sha}:{f}"], cwd=cwd, capture_output=True,
                           text=True, errors="replace")
        comment = ("#",) if f.endswith(HASH_COMMENT) else ("//", "/*", "* ")
        for n, line in enumerate(r.stdout.splitlines(), 1):
            m = not line.lstrip().startswith(comment) and SKIPPED.search(line)
            if m:
                hits.append((f, n, m.group(0).strip(" (")))
    return hits, err


def check_review_pack(qa, out):
    """What the reviewer of the merge request asks for: why it broke, what changed, what a user notices, and
    for each risk how bad it is, what limits it and which test shows that."""
    changes = qa.get("changes")
    if not isinstance(changes, list) or not changes:
        out.append("changes missing: one entry per change group with area, root_cause, fix and behavior_change "
                   "(what a user notices, or 'none: <why>')")
        changes = []
    changes = [c if isinstance(c, dict) else {} for c in changes]
    for i, c in enumerate(changes, 1):
        for k in ("area", "root_cause", "fix", "behavior_change"):
            if not str(c.get(k) or "").strip():
                out.append(f"changes[{i}] {c.get('area', '')}: '{k}' missing".replace(" :", ":"))
    tags = [([c["ticket"]] if c.get("ticket") else []) + list(c.get("tickets") or []) for c in changes]
    for t in qa.get("tickets", []) if changes else []:
        if not any(not x or t["id"] in x for x in tags):
            out.append(f"{t['id']}: no entry in changes covers it")
    risks = qa.get("risks")
    if not isinstance(risks, list):
        out.append("'risks' missing (an empty list says you looked)")
        risks = []
    for r in risks:
        r = r if isinstance(r, dict) else {"risk": str(r)}
        name = str(r.get("risk") or "?")[:50]
        if str(r.get("severity") or "").lower() not in SEVERITIES:
            out.append(f"risk '{name}': severity must be {', '.join(SEVERITIES[:-1])} or {SEVERITIES[-1]}")
        for k in ("mitigation", "evidence"):
            if not str(r.get(k) or "").strip():
                out.append(f"risk '{name}': '{k}' missing"
                           + (" (the test, case or run that shows it, or 'none: <why>')" if k == "evidence" else ""))
    reasons = (qa.get("proof") or {}).get("skipped_tests") or {}
    if not isinstance(reasons, dict):
        out.append("proof.skipped_tests must map a test file to why its tests are skipped")
        reasons = {}
    hits, err = skipped_tests(qa)
    if err:
        out.append(f"skipped tests not checked: {err}")
    for f in dict.fromkeys(h[0] for h in hits):
        if not str(reasons.get(f) or "").strip():
            at = ", ".join(f"line {n} {m}" for g, n, m in hits if g == f)
            out.append(f"{f} has a test that does not run ({at}): run it, or give proof.skipped_tests['{f}'] a reason")


def is_machine_only(qa):
    """True when every ticket names a level with machine_only=true (e.g. fast/chore: lint, docs, pure logic)."""
    lv = levels()
    ts = qa.get("tickets") or []
    return bool(lv and ts) and all(ticket_level_spec(lv, t).get("machine_only") is True for t in ts)


def level_escalation_reasons(qa, t, lv):
    """Return non-empty reason list (or None if diff unreadable) when `t`'s level is below levels.diff_needs."""
    top = lv.get("diff_needs")
    top_spec = level_spec(lv, top)
    spec = ticket_level_spec(lv, t)
    if not (top and top_spec) or spec.get("rank", 0) >= top_spec.get("rank", 0) or t.get("level_reason"):
        return []
    return diff_needs(qa, t["id"], lv)


def needs_fresh_verifier(qa):
    """Fresh verifier is required by default; a level may set fresh_verifier=false for low-risk changes unless
    the diff escalates it to levels.diff_needs."""
    lv = levels()
    ts = qa.get("tickets") or []
    if not (lv and ts):
        return True
    if any(ticket_level_spec(lv, t).get("fresh_verifier", True) for t in ts):
        return True
    for t in ts:
        why = level_escalation_reasons(qa, t, lv)
        if why is None or why:
            return True
    return False


def fingerprint_skipped_for_js(qa, want=None):
    """True when fingerprint.skip_js_only is enabled and the diff touches only JS/assets (no native/deps)."""
    fpc = config().get("fingerprint") or {}
    if not (fpc and fpc.get("skip_js_only")):
        return False
    if want is None:
        b = qa.get("build") or {}
        if not (b.get("base") and b.get("commit")):
            return False
        try:
            want, _ = suggest_channel(b["base"], b["commit"], cwd=(qa.get("proof") or {}).get("cwd"))
        except Exception:
            return False
    return want == "ota"


def check_cases(qa, out, stage):
    cases = qa.get("cases", [])
    ct = commit_time(qa)
    plats = qa.get("platforms", ["ios", "android"])
    grid_mode = evidence_mode() == "grid"
    lv = levels()
    machine_only = is_machine_only(qa)
    if not cases:
        out.append("no cases")
    tickets = {t["id"]: t for t in qa.get("tickets", [])}
    one = next(iter(tickets)) if len(tickets) == 1 else None
    filmed = {tid: set() for tid in tickets}
    for c in cases:
        for k in ("id", "kind", "shows", "expected", "result"):
            if not c.get(k):
                out.append(f"case {c.get('id', '?')}: '{k}' missing")
        tid = c.get("ticket") or one
        if lv and len(tickets) > 1 and c.get("kind") not in ("Machine", "Smoke") and tid not in tickets:
            out.append(f"{c.get('id')}: in a batch each case names its ticket (case.ticket), so its level applies")
        if c.get("kind") != "Machine":
            got = grid_ok(qa, c, out, ct) if c.get("grid") else set()
            videos = [p for p in plats if c.get(p) and not str(c[p]).lower().startswith("not filmed")]
            spec = level_spec(lv, (tickets.get(tid) or {}).get("level"))
            if videos and spec is not None and spec.get("video") is False:
                out.append(f"{c.get('id')}: level {tickets[tid]['level']} takes no video; show it in the screenshot grid")
            elif videos and grid_mode and not c.get("video_reason"):
                out.append(f"{c.get('id')}: a video needs video_reason (the bug is in an interaction: scroll, swipe, "
                           f"animation, keyboard, a multi-step flow); everything else goes in the screenshot grid")
            for p in plats:
                if not c.get(p) and (c.get("grid") or grid_mode):
                    continue  # the grid holds this platform's screens, or there is no video on it, as asked
                if cell_ok(qa, c, p, out, ct):
                    got.add(p)
            if not got:
                out.append(f"{c.get('id')}: " + ("no evidence: a screenshot grid (`grid.py`), or a video with video_reason"
                                                  if grid_mode else "not filmed on any platform"))
            if c.get("before") and not os.path.exists(rel(qa, c["before"])):
                out.append(f"{c['id']}: before {c['before']} does not exist")
            if tid in filmed:
                filmed[tid].update(got)
        if str(c.get("result", "")).lower() not in PASSES:
            out.append(f"{c.get('id')}: result '{c.get('result')}'")
    for tid, t in tickets.items():
        spec = ticket_level_spec(lv, t) if lv else {}
        t_machine = spec.get("machine_only") is True
        kinds = {c.get("kind") for c in cases if (c.get("ticket") or tid) == tid}
        if t.get("kind") == "bug" and not t_machine and "Repro" not in kinds and not repro_by_hand(qa, tid, len(tickets)):
            out.append(f"{tid}: bug without a Repro case (the reported steps, shown on the fixed build)")
        if stage == "ready" and not t_machine:
            need = spec.get("platforms", "all")
            have = filmed.get(tid, set())
            if isinstance(need, int):
                if need > 0 and len(have & set(plats)) < need and not t.get("platform_note"):
                    out.append(f"{tid}: level {t.get('level')} needs evidence on {need} platform(s), has {len(have)}")
            else:
                miss = [p for p in plats if p not in have]
                if miss and not t.get("platform_note"):
                    out.append(f"{tid}: nothing shown on {', '.join(miss)} and no platform_note saying why")
    if not machine_only and not [c for c in cases if c.get("kind") == "Smoke"]:
        out.append("no Smoke case (the app's main journey still works on this build)")


def repro_by_hand(qa, tid, ntickets):
    """`doctor.py --write` moved the Repro case to a hand test because the team's config says a person does it
    (`needs`: "hand: <why>"), and a repro test still shows the bug red on base."""
    needs = config().get("needs") or {}
    mine = lambda x: x.get("ticket") == tid or (ntickets == 1 and not x.get("ticket"))
    return any(mine(h) and h.get("kind") == "Repro" and str(needs.get(h.get("need"), "")).lower().startswith("hand:")
               for h in (qa.get("qa") or {}).get("hand_tests", [])) and \
        any(mine(r) for r in (qa.get("proof") or {}).get("repro", []))


def diff_needs(qa, tid, lv):
    """Why this ticket's diff needs the level named by levels.diff_needs (native code, a dependency, or a path
    matching levels.large_paths), [] when it does not, None when the diff can not be read. Reads the whole
    diff base..commit (in a batch every ticket's level is checked against it) plus the repro's fix_files."""
    b = qa.get("build") or {}
    files = [f for r in (qa.get("proof") or {}).get("repro", []) if r.get("ticket") == tid for f in r.get("fix_files") or []]
    if not (b.get("base") and b.get("commit")):
        return None
    try:
        files += git("diff", "--name-only", b["base"], b["commit"], cwd=(qa.get("proof") or {}).get("cwd")).splitlines()
    except (Exception, SystemExit):
        return None
    extra = re.compile(lv["large_paths"]) if lv.get("large_paths") else None
    why = []
    for f in files:
        if TESTISH.search(f):
            continue
        if NATIVE.search(f) or f.endswith(("package.json", "bun.lock", "yarn.lock", "package-lock.json")) \
                or (extra and extra.search(f)):
            why.append(f)
    return why


def named(text, ids):
    """The ids a text names as whole words: "HT-1." and "HT-1/HT-2" name HT-1, "HT-10" does not."""
    return {i for i in ids if i and re.search(rf"(?<![\w-]){re.escape(str(i))}(?![\w-])", text)}


def check_levels(qa, out):
    """Each ticket names its check level; the level says which checklist items must be answered, on how many
    platforms, whether a video is allowed and whether the design is compared. The level can not be lower than
    the diff needs. No `levels` in config.json: nothing to check."""
    lv = levels()
    if not lv:
        return
    names = list(lv.get("levels", {}))
    items = lv.get("items", {})
    hand_ids = {h.get("id") for h in ((qa.get("qa") or {}).get("hand_tests") or [])}
    case_ids = {c.get("id") for c in qa.get("cases", [])} | hand_ids
    by_hand = set(lv.get("by_hand") or [])  # items only a person checks, e.g. a real phone: a QA hand test
    for t in qa.get("tickets", []):
        level = t.get("level")
        spec = level_spec(lv, level)
        if spec is None:
            out.append(f"{t['id']}: level missing or unknown ('{level}'): one of {', '.join(names)}, "
                       f"chosen by the code the change touches")
            continue
        top = lv.get("diff_needs")
        top_spec = level_spec(lv, top)
        if top and top_spec is None:
            out.append(f"levels.json: diff_needs names '{top}', not one of {', '.join(names)}")
        elif top and spec.get("rank", 0) < top_spec.get("rank", 0) and not t.get("level_reason"):
            why = diff_needs(qa, t["id"], lv)
            if why is None:
                out.append(f"{t['id']}: cannot read the diff build.base..build.commit (set build.base, build.commit, "
                           f"proof.cwd): level {level} can not be checked against it")
            elif why:
                out.append(f"{t['id']}: level {level}, but the diff touches {why[:4]}: that needs level {top} "
                           f"(or tickets[].level_reason)")
        want = spec.get("checklist", [])
        want = list(items) if want == "all" else want
        got = t.get("checklist") or {}
        for k in want + [k for k in got if k in items and k not in want]:
            v = str(got.get(k, "")).strip()
            if not v:
                out.append(f"{t['id']}: checklist '{k}' ({items.get(k, '')}) missing: 'pass: <case id>', 'hand: <hand test id>' or 'n/a: <why>'")
            elif re.match(r"(?i)^n/?a\s*[:(—-]\s*\S", v):
                todo = named(v, hand_ids)
                if todo:
                    out.append(f"{t['id']}: checklist '{k}' says n/a, but a person still has to do it: write "
                               f"'hand: {', '.join(sorted(todo))}'")
            elif re.match(r"(?i)^hand\s*:", v):
                if not named(v[4:], hand_ids):
                    out.append(f"{t['id']}: checklist '{k}' says hand but names no hand test (qa.hand_tests)")
            elif re.match(r"(?i)^pass\b", v):
                if k in by_hand and not named(v[4:], hand_ids):
                    out.append(f"{t['id']}: checklist '{k}' is checked by hand: name the hand test QA runs "
                               f"(qa.hand_tests, pass: <id>)")
                elif not named(v[4:], case_ids):
                    out.append(f"{t['id']}: checklist '{k}' says pass but names no case or hand test of this run "
                               f"(pass: <case id>)")
            else:
                out.append(f"{t['id']}: checklist '{k}' is '{v[:40]}': write 'pass: <case id>', 'hand: <hand test id>' or 'n/a: <why>'")
        for k in got:
            if k not in items:
                out.append(f"{t['id']}: checklist item '{k}' is not one of {', '.join(items)}")
        if spec.get("figma"):
            f = str(t.get("figma", ""))
            if not (f.startswith("http") or re.match(r"(?i)^none\s*:\s*\S", f)):
                out.append(f"{t['id']}: level {level} is checked against the design: tickets[].figma is the Figma node "
                           f"link, or 'none: <why>' (ask BA/Design when the ticket has none)")


def check_ready_limit(qa, out):
    """At most N tickets per project wait for QA. ready_limit.cmd gets this run's ticket ids and prints the ids
    already in Ready for Test, one per line; it fails (exit non-zero) on an id it can not place. The project is
    the id's key prefix (MD-12 -> MD)."""
    rl = config().get("ready_limit") or {}
    if not rl.get("max") or not rl.get("cmd"):
        return
    import shlex
    ids = [t["id"].lstrip("#") for t in qa.get("tickets", [])]
    cmd = os.path.expanduser(rl["cmd"]) + " " + " ".join(shlex.quote(i) for i in ids)
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=180)
    except Exception as e:
        out.append(f"ready_limit: `{rl['cmd']}` did not answer ({e}): cannot tell how many tickets wait for QA")
        return
    if r.returncode:
        out.append(f"ready_limit: `{rl['cmd']}` failed ({(r.stderr or r.stdout).strip()[:200]}): cannot tell how "
                   f"many tickets wait for QA")
        return
    waiting = {x.strip().lstrip("#") for x in r.stdout.splitlines() if x.strip()}
    project = lambda i: (re.match(r"([A-Za-z][A-Za-z0-9_]*)-\d+$", i) or re.match(r"()", "")).group(1).upper()
    for proj in sorted({project(i) for i in ids}):
        after = {i for i in waiting | set(ids) if project(i) == proj}
        if len(after) > int(rl["max"]):
            out.append(f"Ready for Test{' in ' + proj if proj else ''} would hold {len(after)} tickets, at most "
                       f"{rl['max']}: cross-check another developer's ticket before handing over more "
                       f"(waiting: {', '.join(sorted(after - set(ids)))})")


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
    same = b.get("same_as") or {}
    if b.get("channel") == "local" and not str(same.get("env_compare", "")).upper().startswith("SAME"):
        steps.append("writer: env_compare.py <local env> cmd:<CI env pull> must print SAME before any clip")
    # Nothing to compare with while QA has no build yet; `shipped` checks that one.
    if b.get("channel") == "local" and (same.get("compare") or b.get("ref")) and str(same.get("compare", "")).upper() != "SAME":
        steps.append("writer: build_compare.py <QA artifact> <local release build> must print SAME before any clip")
    split = batch_split(qa)
    if split:
        steps.insert(0, split)
    if config().get("fingerprint") and not b.get("fingerprint") and not fingerprint_skipped_for_js(qa):
        steps.append("writer: `verdict.py ships qa.json --write` (runtime fingerprint, base vs head: OTA or binary)")
    if any(x.startswith("ota_first") for x in out):
        steps.append(("writer: publish the OTA" if config().get("ota_publish") == "auto" else
                      "writer: ask the user, then publish the OTA") +
                     " to QA's channel; `verdict.py shipped qa.json -- ota --url <manifest> --runtime <rt> --platform <p> "
                     "--channel <ch>`; build.channel ota, build.ref the update id; the evidence is shot on it")
    if any("level" in x or "checklist" in x for x in out):
        steps.append("writer: set tickets[].level and answer its checklist (pass: <case id>, hand: <hand test id> or n/a: <why>)")
    if not (qa.get("doctor") or {}).get("at") and any(c.get("needs") for c in qa.get("cases", [])):
        steps.append("verifier: `doctor.py qa.json --write`: can this setup run every case? What it can not goes to a person now")
    left = [c.get("id") for c in qa.get("cases", []) if c.get("kind") != "Machine"
            and str(c.get("result", "")).lower() not in PASSES]
    if left:
        what = ("shoot a screenshot grid per case (`grid.py`), a video only for cases with video_reason"
                if evidence_mode() == "grid" else "film")
        steps.append(f"verifier(s), one per area: {what}: {len(left)} case(s): {' '.join(left)}; "
                     f"Machine cases take their result from proof.log")
    if any(x.startswith(("changes", "risk ")) or "in changes covers" in x or "does not run (" in x for x in out):
        steps.append("writer: fill changes[] and each risk's severity, mitigation and evidence; run or explain skipped tests")
    steps.append("verifier: `verdict.py record qa.json --stage ready` (one PASS settles both merge and ready)")
    steps.append("merge request description: `report.py mr qa.json [--ticket X]`")
    steps.append("after PASS ready: report.py html/comment (drafts), then " + publish_step(b))
    steps.append("after `shipped`: report.py publish, post the comment, move the ticket")
    return steps


def batch_split(qa):
    """A batch shares one build: a native change in one ticket rebuilds and refilms all of them. Tickets whose
    fix is JS only go Ready sooner on their own."""
    tickets = [t["id"] for t in qa.get("tickets", [])]
    if len(tickets) < 2:
        return None
    files = {t: set() for t in tickets}
    for r in (qa.get("proof") or {}).get("repro", []):
        if r.get("ticket") in files:
            files[r["ticket"]].update(r.get("fix_files") or [])
    known = {t: fs for t, fs in files.items() if fs}
    native = [t for t, fs in known.items() if any(NATIVE.search(f) and not TESTISH.search(f) for f in fs)]
    js = [t for t in known if t not in native]
    if native and js:
        return (f"writer: split the batch: {', '.join(js)} change JS only, {', '.join(native)} change native code; "
                f"one qa.json each, so a native rebuild does not refilm the JS tickets")
    return None


TICKET_SAYS = {
    "story": "tickets[].story: As a <who>, I want <what>, so that <why>",
    "user_sees": "tickets[].user_sees: rows of {where, before, after}, in screen words",
    "other_apps": "tickets[].other_apps: which other apps change and the case that shows it, or 'none: <why>'",
    "side_effects": "tickets[].side_effects: what else changes for a user, or 'none: <why>'",
    "mr": "tickets[].mr: the merge request link",
}


def check_comment(qa, out):
    """config.json `comment_requires`: what the ticket comment must say, checked before it is written. A list for
    every ticket, or one per level: {"small": ["user_sees"], "*": [...]}."""
    rule = config().get("comment_requires") or []
    for t in qa.get("tickets", []):
        need = rule.get(t.get("level"), rule.get("*", [])) if isinstance(rule, dict) else rule
        for k in need:
            v = t.get(k)
            if k == "not_checked":
                if not isinstance(qa.get("not_checked"), list):
                    v = "not_checked: rows of {what, who, why} (an empty list says all was checked)"
                    if v not in out:
                        out.append(v)
            elif k == "user_sees":
                rows = v if isinstance(v, list) else []
                if not rows or any(not str(r.get(x) or "").strip(" -—") for r in rows for x in ("before", "after")):
                    out.append(f"{t['id']}: {TICKET_SAYS[k]}")
            elif not str(v or "").strip(" -—"):
                out.append(f"{t['id']}: {TICKET_SAYS.get(k, 'tickets[].' + k)} missing")
    for n in qa.get("not_checked") or []:
        for k in ("what", "who"):
            if not str(n.get(k) or "").strip(" -—"):
                out.append(f"not_checked '{n.get('what', '?')}': '{k}' missing")


def check_design(qa, out):
    """A ticket whose design file is here: no text differs and no screen is missing in silence (design_check.py)."""
    import importlib.util
    p = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "wreck-it", "scripts", "design_check.py")
    if not os.path.exists(p):
        return
    spec = importlib.util.spec_from_file_location("wreckit_design", os.path.realpath(p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for t in qa.get("tickets", []):
        out += m.problems(qa, t, config())


def check_handoff(qa, out):
    check_comment(qa, out)
    check_design(qa, out)
    b = qa.get("build", {})
    for k in ("version", "channel", "bundle", "commit") + (() if b.get("channel") == "local" else ("ref",)):
        if not b.get(k):
            out.append(f"build.{k} missing (QA asks which build has the fix)")
    fpc = config().get("fingerprint")
    if b.get("ships") == "ota" and fpc and not (b.get("base") and b.get("commit")):
        out.append("build.base and build.commit are needed to check an OTA against the diff and the fingerprint")
    if b.get("fingerprint") and fpc and fpc.get("install") and not b["fingerprint"].get("deps_installed"):
        out.append("build.fingerprint was taken without fingerprint.install: `verdict.py ships qa.json --write` again")
    if b.get("ships") not in ("ota", "binary", "deploy", "none"):
        out.append("build.ships missing: ota, binary, deploy or none (what QA gets); `verdict.py ships qa.json` reads the diff")
    elif b.get("base") and b.get("commit"):
        try:
            want, why = suggest_channel(b["base"], b["commit"], cwd=(qa.get("proof") or {}).get("cwd"))
        except Exception:
            want, why = None, []
        fp = b.get("fingerprint") or {}
        cwd = (qa.get("proof") or {}).get("cwd")
        try:
            here = f"{full_sha(b['base'], cwd=cwd)}..{full_sha(b['commit'], cwd=cwd)}"
        except (Exception, SystemExit):
            here = None
        if fp and here and fp.get("commits") != here:
            out.append("build.fingerprint was taken on another base or commit: `verdict.py ships qa.json --write` again")
            fp = {}
        changed = [p for p, v in fp_platforms(fp).items() if v.get("base") != v.get("head")]
        native = bool(why) and why[0].startswith("native files changed")
        deps_seen = bool(fp) and bool(fp.get("deps_installed"))
        if b["ships"] == "ota" and changed:
            out.append(f"build.ships is ota but the runtime fingerprint changed on {', '.join(changed)}: QA needs a new binary")
        elif b["ships"] == "ota" and fpc and not fp and not fingerprint_skipped_for_js(qa, want):
            out.append("build.fingerprint missing: `verdict.py ships qa.json --write` compares base and head before an OTA")
        elif want == "binary" and b["ships"] == "ota" and not b.get("ships_reason") and (native or not deps_seen):
            note = (" (an unchanged fingerprint does not cover plugin or patch files)" if fp and native else
                    " (the fingerprint hashed the same installed deps on both sides: set fingerprint.install)" if fp else "")
            out.append(f"build.ships is ota but the diff needs a binary ({'; '.join(why)}); fix it or give build.ships_reason"
                       + note)
    if is_ota_first(b):
        if b.get("channel") != "ota" or not b.get("ref"):
            out.append("ota_first: a JS fix reaches QA as an OTA before the evidence is shot: publish it, set "
                       "build.channel to ota and build.ref to the update id, then shoot on the build QA has")
        sha = b.get("commit", "")
        try:
            full = full_sha(sha, cwd=(qa.get("proof") or {}).get("cwd")) if sha else ""
        except SystemExit:
            full = sha
        shipped_ = full and (pending_publish(full, qa.get("_path", "")) or
                             any(e.get("published") for e in records(vload(full)) if same_qa(e, qa.get("_path", ""))))
        if not shipped_:
            out.append("ota_first: no `verdict.py shipped qa.json -- ota --url .. --runtime .. --platform ..` yet: "
                       "artifact_check proves the OTA QA installs is out and is this build")
    if b.get("channel") == "local":
        # A local release build counts for Ready when it is the same build QA gets:
        # same commit, same env file, release config, same runtime as what ships.
        same = b.get("same_as") or {}
        for k in ("env", "runtime", "config"):
            if not same.get(k):
                out.append(f"build.same_as.{k} missing: a local build counts for Ready only when it is made like QA's "
                           f"(the CI env source, release config, the runtime QA's binary has)")
        if not str(same.get("env_compare", "")).upper().startswith("SAME"):
            out.append("build.same_as.env_compare is not SAME: run `env_compare.py <local env> cmd:<CI env pull>` "
                       "before the first clip (a flag compiled into the JS is invisible to build_compare)")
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
        if not TICKET.match(str(s.get("ticket", ""))) and not SHA.match(str(s.get("fixed_in", ""))):
            out.append(f"side defect '{s.get('what')}' has no ticket id and no fixed_in commit; "
                       f"fix it in a commit of its own or create a ticket before handoff")
    for q in qa.get("questions", []):
        if not q.get("owner"):
            out.append(f"question '{q.get('q', '')[:50]}' has no owner (a person's name)")
        if str(q.get("audience", "")).lower() not in ("qa", "product", "dev", "customer"):
            out.append(f"question '{q.get('q', '')[:50]}' has no audience (qa, product, dev or customer): only qa "
                       f"questions go in the QA comment; a defect the machine found is a side_defects ticket, not a question")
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
    for k in ("side_defects", "questions", "dependencies"):
        if k not in qa:
            out.append(f"'{k}' missing (an empty list says you looked)")
    if (qa.get("language") or config().get("language") or "en") == "en":
        bad = [s for s in strings({k: v for k, v in qa.items() if k not in ("tickets",)}) if VI.search(s)]
        if bad:
            out.append(f"{len(bad)} text field(s) are not English, e.g. '{bad[0][:60]}'")


def check_level_escalation(qa, out):
    """Guard against claiming a low-risk level (machine_only or fresh_verifier=false) on a diff that needs diff_needs."""
    lv = levels()
    if not lv:
        return
    top = lv.get("diff_needs")
    top_spec = level_spec(lv, top)
    if not (top and top_spec):
        return
    for t in qa.get("tickets", []):
        level = t.get("level")
        spec = level_spec(lv, level)
        if not spec or not (spec.get("machine_only") or spec.get("fresh_verifier") is False):
            continue
        why = level_escalation_reasons(qa, t, lv)
        if why is None:
            out.append(f"{t['id']}: cannot read the diff build.base..build.commit (set build.base, build.commit, "
                       f"proof.cwd): level {level} can not be checked against it")
        elif why:
            out.append(f"{t['id']}: level {level}, but the diff touches {why[:4]}: that needs level {top} "
                       f"(or tickets[].level_reason)")


def run_checks(qa, stage):
    out = []
    if not qa.get("tickets"):
        out.append("tickets missing")
    check_proof(qa, out)
    check_budget(qa, out)
    check_cases(qa, out, stage)
    check_review_pack(qa, out)
    if stage == "ready":
        check_handoff(qa, out)
        check_levels(qa, out)
        check_ready_limit(qa, out)
    else:
        check_level_escalation(qa, out)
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


def records(entry):
    """Every record of one sha, newest first (the file holds the latest; `history` the older ones)."""
    return [entry] + entry.get("history", [])[::-1] if entry else []


def ticket_ids(e):
    return [t.lstrip("#") for t in e.get("tickets") or []]


def decides(e, purpose):
    """Whether this record settles `purpose`: a merge is settled by the latest merge record (or a later ready
    PASS); a resolve by the latest ready or release record. A ready ISSUES never takes back a merge PASS."""
    if e.get("verdict") == "WAIVED":
        return True
    if purpose == "merge":
        return e.get("stage") == "merge" or (e.get("verdict") == "PASS" and e.get("stage") in ("ready", "release"))
    return e.get("stage") in ("ready", "release")


def passes(e, purpose):
    if e.get("verdict") == "WAIVED":
        return True
    if e.get("verdict") != "PASS":
        return False
    return purpose == "merge" or e.get("stage") == "release" or bool(e.get("published"))


def covers(entry, purpose, ticket):
    """One sha can hold several sessions (a batch and a single ticket verified on the same commit). Each
    ticket is settled by the newest record that names it (or names no ticket) and decides the purpose, so a
    later session never hides an earlier one and a later ISSUES does supersede an older PASS. Without
    --ticket every ticket recorded on the sha must pass."""
    recs = records(entry)
    want = [ticket.lstrip("#")] if ticket else sorted({t for e in recs for t in ticket_ids(e)}) or [""]
    for t in want:
        e = next((e for e in recs if decides(e, purpose) and (not t or not ticket_ids(e) or t in ticket_ids(e))), None)
        if not e or not passes(e, purpose):
            return False
    return True


def ready_record(entry, qa_path):
    """The ready PASS that `shipped` marks: the newest one recorded from this qa.json, not just the newest on
    the sha (another session on the same commit would otherwise get this build's publish)."""
    mine = [e for e in records(entry) if e.get("stage") == "ready" and same_qa(e, qa_path)]
    return mine[0] if mine and mine[0].get("verdict") == "PASS" else None


def same_qa(e, qa_path):
    return os.path.realpath(e.get("qa", "")) == os.path.realpath(qa_path)


# A base run that dies loading the test (a helper the branch added and `files` forgot, a syntax error) is not
# the bug showing: without `expect`, these outputs make the base result "error", not "fail".
# Only signs that the test never ran. A bare SyntaxError or ENOENT is often the bug itself (JSON.parse(""),
# a missing file), so they are not here; jest wraps a real load failure in "Test suite failed to run" anyway.
LOAD_ERROR = re.compile(r"Test suite failed to run|Cannot find module|Module not found|ModuleNotFoundError|"
                        r"No tests found|command not found|can't open file|^ImportError", re.M)


PROVE_PREFIX = "wreckit-prove-"
SKIP_CLONE = re.compile(r"(^|/)(\.claude/worktrees|ios|android|\.expo|build|dist|coverage|\.gradle|Pods|DerivedData)/$|\.DS_Store$|\.log$")


def clone_tree(src, dst):
    """Copy-on-write copy: one clonefile(2) for a whole directory on APFS, reflink on Linux, plain copy last.
    Symlinks are kept as they are, so a relative workspace link (node_modules/@scope/pkg -> ../../packages/pkg)
    points into the worktree, not back into the user's tree."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if sys.platform == "darwin":
        import ctypes
        try:
            if ctypes.CDLL("libc.dylib", use_errno=True).clonefile(src.encode(), dst.encode(), 1) == 0:
                return
        except Exception:
            pass
    r = subprocess.run(["cp", "-a", "--reflink=auto", src, dst], capture_output=True)
    if r.returncode:
        subprocess.check_call(["cp", "-pR", src, dst])


def clone_list(top, pr):
    """The ignored files the commit needs to run its tests but git does not hold: dependency dirs and env
    files by default, plus proof.clone (paths relative to the repo root). Build output is never cloned: a test
    that needs it builds it in proof.setup, so the proof never reads something built from other code."""
    found = git("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", cwd=top).splitlines()
    want = [f for f in found if not SKIP_CLONE.search(f) and
            (re.search(r"(^|/)node_modules/$|(^|/)\.venv/$|(^|/)vendor/bundle/$", f) or re.search(r"(^|/)\.env[^/]*$", f))]
    for extra in pr.get("clone") or []:
        if os.path.exists(os.path.join(top, extra)):
            want.append(extra)
    return sorted(set(f.rstrip("/") for f in want))


def sweep_worktrees(top):
    """A prove killed before its cleanup leaves its worktree behind; remove those whose process is gone."""
    entries = git("worktree", "list", "--porcelain", cwd=top).split("\n\n")
    for e in entries:
        m = re.search(r"^worktree (.+)$", e, re.M)
        name = os.path.basename(m.group(1)) if m else ""
        p = re.match(PROVE_PREFIX + r"(\d+)-", name)
        if not p:
            continue
        try:
            os.kill(int(p.group(1)), 0)
            continue  # still running
        except OSError:
            pass
        drop_worktree(top, m.group(1))
    subprocess.run(["git", "worktree", "prune"], cwd=top, capture_output=True)


def drop_worktree(top, path):
    """Unregister at once; delete the files in the background (a cloned node_modules takes ~10s to unlink)."""
    import tempfile
    trash = None
    if os.path.exists(path):
        trash = tempfile.mkdtemp(prefix="wreckit-trash-", dir=os.path.dirname(path))  # same filesystem: rename works
        os.rename(path, os.path.join(trash, "wt"))
    subprocess.run(["git", "worktree", "prune"], cwd=top, capture_output=True)
    if trash:
        subprocess.Popen(["rm", "-rf", trash], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Worktree:
    """A throwaway checkout of one commit. Every run of `prove` happens here; the user's tree is only read
    (to clone ignored deps), never written, so nothing they have open or uncommitted can be lost or proven."""

    def __init__(self, top, sha, pr):
        import tempfile
        self.top, self.sha = top, sha
        root = os.environ.get("WRECKIT_PROVE_DIR") or tempfile.gettempdir()
        self.path = os.path.join(os.path.realpath(root), f"{PROVE_PREFIX}{os.getpid()}-{sha[:10]}")
        subprocess.run(["git", "worktree", "add", "--detach", "--force", self.path, sha], cwd=top,
                       check=True, capture_output=True, text=True)
        self.cloned = clone_list(top, pr)
        for f in self.cloned:
            if not os.path.lexists(os.path.join(self.path, f)):
                clone_tree(os.path.join(top, f), os.path.join(self.path, f))

        self.target = sha

    def reset(self):
        """Back to the commit (plus what proof.setup made) exactly: tracked files restored, untracked files
        removed, cloned deps and ignored build output kept."""
        git("reset", "-q", "--hard", self.target, cwd=self.path)
        git("clean", "-fdq", cwd=self.path)

    def keep_setup(self):
        """What proof.setup wrote outside .gitignore (codegen, a flag) becomes a local commit in the worktree,
        so the resets between runs keep it. The user's repo only sees a dangling commit, swept with the worktree."""
        if git("status", "--porcelain", cwd=self.path):
            git("add", "-A", cwd=self.path)
            git("-c", "user.name=prove", "-c", "user.email=prove@localhost", "commit", "-qm", "prove setup",
                "--no-verify", cwd=self.path)
            self.target = git("rev-parse", "HEAD", cwd=self.path)

    def close(self):
        drop_worktree(self.top, self.path)


def repro_on_base(qa, pr, wt, rel_cwd, run):
    """Run every repro command at head, then with the fix taken out: each file the branch changed since
    build.base (or only the repro's `fix_files`), except the repro's own test files, goes back to its base
    version (a file the branch added is removed). Both runs happen in the throwaway worktree, which is
    reset to the commit before each one."""
    base = (qa.get("build") or {}).get("base")
    reps = [x for x in pr.get("repro", []) if x.get("command") and x.get("files")]
    if not reps:
        return [], True
    if not base:
        return ["---- repro\nbuild.base missing: cannot run repro on base\n"], False
    top, sha = wt.path, wt.sha
    changes = [l.split("\t", 1) for l in git("diff", "--name-status", "--no-renames", base, sha, cwd=top).splitlines()]
    lines, ok = [], True
    bump = [0.0]

    def touch(paths):
        # caches keyed on mtime and size (.pyc, make, tsc incremental) must not serve one side to the other
        bump[0] = max(bump[0], time.time()) + 2
        for p in paths:
            f = os.path.join(top, p)
            if os.path.exists(f):
                os.utime(f, (bump[0], bump[0]))

    norm = lambda fs: {os.path.normpath(os.path.join(rel_cwd, f)) for f in fs} | set(fs)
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
        if not swap:
            ok = False
            lines.append(f"repro\terror\t-\t{x['command']}\n")
            lines.append(f"---- repro {x.get('test', '')}: nothing to take out (no changed file outside the test files)\n")
            continue
        wt.reset()
        hc, hout = run(x["command"])
        wt.reset()
        for st, path in swap:
            if st.startswith("A"):
                git("rm", "-q", "--", path, cwd=top)
            else:
                git("checkout", base, "--", path, cwd=top)
        touch(p for st, p in swap)
        bc, bout = run(x["command"])
        wt.reset()
        touch(p for st, p in swap)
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


def skill_version():
    try:
        return git("rev-parse", "--short", "HEAD", cwd=os.path.dirname(os.path.realpath(__file__)))
    except Exception:
        return "?"


def toolchain(commands, run):
    """"node v22.1.0, bun 1.4.5": versions of the tools the commands name, asked where the tests run. node is
    always asked: the package managers hand the tests to it."""
    words = set(re.findall(r"[\w.-]+", " ".join(c or "" for c in commands)))
    words |= {"bun"} if "bunx" in words else set()
    words |= {"node"} if words & {"bun", "npm", "npx", "pnpm", "yarn"} else set()
    got = []
    for t in (t for t in TOOLS if t in words):
        rc, out = run(f"{t} version" if t == "go" else f"{t} --version")
        m = not rc and re.search(r"v?\d+\.\d+[\w.+-]*", out)
        if m:
            got.append(f"{t} {m.group(0)}")
    return ", ".join(got)


def prove(qa, pr, log, quick=False):
    """`quick` is for a round of fixes: the repros and `proof.quick` (the tests near the change) only, written to
    a log of its own that no stage reads. The round ends with a full prove."""
    main_cmd = pr.get("quick") or "" if quick else pr["command"]
    cwd = pr.get("cwd") or os.getcwd()
    top = git("rev-parse", "--show-toplevel", cwd=cwd)
    rel_cwd = os.path.relpath(os.path.realpath(cwd), os.path.realpath(top))
    want = (qa.get("build") or {}).get("commit") or "HEAD"
    sha = full_sha(want, cwd=top)
    import shlex
    real_top = os.path.realpath(top)
    for cmd in [pr.get("setup", ""), main_cmd] + [x.get("command", "") for x in pr.get("repro", [])]:
        try:
            words = shlex.split(cmd or "")
        except ValueError:
            words = (cmd or "").split()
        for w in words:
            p = os.path.expanduser(w.split("=", 1)[-1])
            if os.path.isabs(p) and (os.path.realpath(p) + "/").startswith(real_top + "/"):
                sys.exit(f"prove: a command names a path in your tree ({w}); write it relative to proof.cwd, "
                         f"so it runs in the worktree of {sha[:10]}: {cmd}")
    dirty = git("status", "--porcelain", cwd=top)
    if dirty:
        print(f"prove: your tree has uncommitted files; they are not part of {sha[:10]} and are not proven "
              f"(nothing in your tree is touched)")
    sweep_worktrees(top)
    t = time.time()
    wt = Worktree(top, sha, pr)
    import tempfile
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": tempfile.mkdtemp(prefix="prove-pyc-")}
    here = os.path.join(wt.path, rel_cwd)

    def run(cmd):
        r = subprocess.run(cmd, shell=True, cwd=here, capture_output=True, text=True, env=env)
        return r.returncode, (r.stdout + r.stderr)[-200000:]

    try:
        setup = ""
        if pr.get("setup"):
            sc, sout = run(pr["setup"])
            setup = f"---- setup (exit {sc})\n{sout[-20000:]}\n"
            if sc:
                with open(log, "w") as f:
                    f.write(f"sha={sha}\nexit={sc}\nisolated=worktree\n---- setup failed: {pr['setup']}\n{sout[-20000:]}\n")
                sys.exit(f"{log}: proof.setup exited {sc} in the worktree of {sha[:10]}")
            wt.keep_setup()
        wt.reset()
        tools = toolchain([pr.get("setup", ""), main_cmd] + [x.get("command", "") for x in pr.get("repro", [])], run)
        rc, out = run(main_cmd) if main_cmd else (0, "")
        lines, rep_ok = repro_on_base(qa, pr, wt, rel_cwd, run)
    finally:
        wt.close()
    with open(log, "w") as f:
        f.write(f"sha={sha}\nexit={rc}\nisolated=worktree\nwreckit={skill_version()}\nseconds={time.time() - t:.0f}\n"
                f"proved_at={time.time():.0f}\n"
                f"cloned={','.join(wt.cloned)}\ntoolchain={tools}\ncommand={main_cmd}\n" + ("quick=1\n" if quick else "") +
                "".join(l for l in lines if l.startswith("repro\t")) + setup +
                f"---- output\n{out}\n" + "".join(l for l in lines if not l.startswith("repro\t")))
    print(f"{log}: exit {rc} at {sha[:10]} ({time.time() - t:.0f}s, isolated worktree)" +
          "".join(f"\n  {l.split(chr(9))[3].strip()}: base {l.split(chr(9))[1]}, head {l.split(chr(9))[2]}"
                  for l in lines if l.startswith("repro\t")) +
          ("\nquick: counts for no stage; run `prove` without --quick before you shoot or record" if quick else ""))
    sys.exit(rc or (0 if rep_ok else 3))


def json_at(text, path):
    v = json.loads(text)
    for k in path.split("."):
        v = v[int(k)] if isinstance(v, list) else v[k]
    return str(v)


def fingerprints(qa):
    """config.json `fingerprint`: {"cmd": "... {platform} ...", "cwd": "<dir in the repo>", "json_path":
    "data.hash", "platforms": [...], "install": "<command>"}. Runs the command in a throwaway worktree of
    build.base and of build.commit and returns {platform: {"base": hash, "head": hash}, "commits":
    "<base>..<head>", "deps_installed": bool}. The worktrees get the deps of the current checkout (cloned
    like `prove`), so both sides hash the same installed native modules: only with `install` (run in each
    worktree first, e.g. `bun install --frozen-lockfile`) does the hash see a dependency change."""
    fpc = config().get("fingerprint")
    if not fpc:
        return None
    b = qa.get("build") or {}
    top = git("rev-parse", "--show-toplevel", cwd=(qa.get("proof") or {}).get("cwd"))
    plats = fpc.get("platforms") or [p for p in qa.get("platforms", ["ios", "android"]) if p in ("ios", "android")]
    res, shas = {}, []
    for side, ref in (("base", b.get("base")), ("head", b.get("commit"))):
        if not ref:
            sys.exit(f"build.{'base' if side == 'base' else 'commit'} missing: the fingerprint compares base and head")
        sha = full_sha(ref, cwd=top)
        shas.append(sha)
        wt = Worktree(top, sha, {"clone": fpc.get("clone") or []})
        try:
            if fpc.get("install"):
                r = subprocess.run(fpc["install"], shell=True, cwd=wt.path, capture_output=True, text=True, timeout=1800)
                if r.returncode:
                    sys.exit(f"fingerprint install at {side} {sha[:10]} exited {r.returncode}: {(r.stdout + r.stderr)[-600:]}")
            for plat in plats:
                cmd = fpc["cmd"].replace("{platform}", plat)
                r = subprocess.run(cmd, shell=True, cwd=os.path.join(wt.path, fpc.get("cwd", ".")),
                                   capture_output=True, text=True, timeout=900)
                if r.returncode:
                    sys.exit(f"fingerprint at {side} {sha[:10]} ({plat}) exited {r.returncode}: {(r.stdout + r.stderr)[-600:]}")
                try:
                    h = json_at(r.stdout, fpc["json_path"]) if fpc.get("json_path") else r.stdout.strip().splitlines()[-1]
                except Exception:
                    sys.exit(f"fingerprint at {side} ({plat}): no hash in its output: {r.stdout[-300:]}")
                res.setdefault(plat, {})[side] = h.strip()
        finally:
            wt.close()
    res["commits"] = "..".join(shas)
    res["deps_installed"] = bool(fpc.get("install"))
    return res


def fp_platforms(fp):
    return {p: v for p, v in (fp or {}).items() if isinstance(v, dict)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("prove"); s.add_argument("qa")
    s.add_argument("--quick", action="store_true", help="between fixes: only the repros and proof.quick; counts for no stage")
    s = sub.add_parser("status"); s.add_argument("qa"); s.add_argument("--stage", default="ready")
    s = sub.add_parser("record"); s.add_argument("qa"); s.add_argument("--stage", required=True, choices=["merge", "ready"])
    s.add_argument("--verifier", required=True)
    s = sub.add_parser("check"); s.add_argument("sha"); s.add_argument("--for", dest="purpose", default="merge",
                                                                          choices=["merge", "resolve"])
    s.add_argument("--ticket", default="")
    s = sub.add_parser("waive"); s.add_argument("sha"); s.add_argument("--quote", required=True)
    s.add_argument("--ticket", action="append", default=[])
    s = sub.add_parser("ships"); s.add_argument("qa"); s.add_argument("--write", action="store_true")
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
        fpc = config().get("fingerprint") or {}
        skip_fp = fingerprint_skipped_for_js(qa, want)
        fp = (fingerprints(qa) if fpc and want in ("ota", "binary") and not skip_fp
              and not (why and "no OTA library" in why[0]) else None)
        if skip_fp:
            why = why + ["runtime fingerprint skipped (skip_js_only: no native or dependency files changed)"]
        if fp is not None:
            changed = [p for p, v in fp_platforms(fp).items() if v.get("base") != v.get("head")]
            native = want == "binary" and why and why[0].startswith("native files changed")
            deps = want == "binary" and why and why[0].startswith("dependency files changed")
            if changed:
                want, why = "binary", [f"runtime fingerprint changed on {', '.join(changed)}"] + [f"(diff: {w})" for w in why]
            elif deps and not fp["deps_installed"]:
                why = why + ["runtime fingerprint unchanged, but both worktrees hashed the same installed deps: "
                             "set fingerprint.install so each side installs its own lockfile"]
            elif native:
                # the fingerprint does not hash every config plugin's code: a config plugin can patch a native pod
                # at install time and keep the same fingerprint
                why = why + ["runtime fingerprint unchanged, but it does not hash every plugin or patch file: a binary"]
            else:
                want, why = "ota", ["runtime fingerprint unchanged on " + ", ".join(fp_platforms(fp))] + [f"(diff: {w})" for w in why]
        print(want + "\n" + "\n".join(f"- {w}" for w in why))
        if a.write:
            raw = json.load(open(a.qa))
            if fp is not None:
                raw.setdefault("build", {})["fingerprint"] = fp
            raw.setdefault("build", {}).setdefault("ships", want)
            json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)
            wrote = "build.fingerprint" if fp is not None else f"build.ships={raw['build']['ships']}"
            print(f"written to {a.qa}: {wrote}" + ("" if raw["build"]["ships"] == want else
                  f" (build.ships stays {raw['build']['ships']}: change it yourself if the line above disagrees)"))
        return

    if a.cmd == "shipped":
        qa = load_qa(a.qa)
        b = qa.get("build") or {}
        sha = full_sha(b.get("commit", ""), cwd=(qa.get("proof") or {}).get("cwd"))
        top = vload(sha)
        e = ready_record(top, a.qa)
        early = not e and is_ota_first(b)
        if not e and not early:
            sys.exit(f"no ready PASS from {a.qa} on {sha[:10]}: `shipped` only marks a verified build as out")
        if early and not a.check_args:
            sys.exit("ota_first: before the ready PASS only artifact_check counts: `shipped qa.json -- ota --url .. "
                     "--runtime .. --platform ..`")
        rest = [x for x in a.check_args if x != "--"]
        if rest:
            chk = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "wreck-it", "scripts", "artifact_check.py")
            r = subprocess.run(["python3", os.path.realpath(chk)] + rest, capture_output=True, text=True)
            print(r.stdout.strip() + ("\n" + r.stderr.strip() if r.stderr.strip() else ""))
            if r.returncode:
                sys.exit("artifact_check failed: what QA would install is not the build that was verified")
            try:
                got_id = json.loads(r.stdout.strip().splitlines()[-1]).get("id")
            except Exception:
                got_id = None
            refs = ota_refs(b)
            if is_ota_first(b) and b.get("channel") == "ota" and refs and got_id:
                plat = rest[rest.index("--platform") + 1] if "--platform" in rest[:-1] else None
                want = refs.get(plat) or refs.get("*")
                if not want:
                    sys.exit(f"build.ref names no update for platform {plat}: give it as {{\"{plat}\": \"<update id>\", ...}}")
                if not names_ref(want, got_id):
                    sys.exit(f"the OTA on the channel is {got_id}, build.ref is {want}: the evidence was shot on "
                             f"another update")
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
        if early:  # the OTA is out before the evidence; the ready record picks this up
            os.makedirs(DIR, exist_ok=True)
            try:
                pend = json.load(open(pending_path(sha)))
            except Exception:
                pend = {}
            pend[os.path.realpath(a.qa)] = pub
            json.dump(pend, open(pending_path(sha), "w"), indent=1)
            print(f"OTA recorded as out for {sha[:10]}: shoot the evidence on it, then record --stage ready")
            return
        e["published"] = e.get("published", []) + [pub]  # e is inside `top`, so this edits the right record
        json.dump(top, open(vpath(sha), "w"), indent=1)
        print(f"published recorded for {sha[:10]}: the ticket can move (check --for resolve)")
        return

    if a.cmd == "prove":
        qa = load_qa(a.qa)
        pr = qa.get("proof", {})
        import signal
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):  # run the `finally` that drops the worktree
            signal.signal(sig, lambda n, f: sys.exit(128 + n))
        log = rel(qa, pr.get("log", "proof.log"))
        if a.quick:
            if not (pr.get("quick") or [x for x in pr.get("repro", []) if x.get("command") and x.get("files")]):
                sys.exit("prove --quick: no repro and no proof.quick to run")
            log = os.path.splitext(log)[0] + "-quick.log"
        prove(qa, pr, log, a.quick)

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
        if a.verifier == qa.get("writer") and needs_fresh_verifier(qa):
            out.append("the verifier is the writer: a fresh agent that did not write the change must record")
        sha = qa.get("build", {}).get("commit", "")
        sha = full_sha(sha, cwd=qa.get("proof", {}).get("cwd")) if sha else ""
        if not sha:
            sys.exit("build.commit missing")
        entry = {"verdict": "ISSUES" if out else "PASS", "stage": a.stage, "sha": sha,
                 "tickets": [t["id"] for t in qa.get("tickets", [])], "qa": os.path.abspath(a.qa),
                 "verifier": a.verifier, "writer": qa.get("writer"), "issues": out, "at": time.strftime("%FT%TZ", time.gmtime())}
        if entry["verdict"] == "PASS" and a.stage == "ready":  # same sha, same build: a re-record stays shipped
            prev = next((e for e in records(vload(sha)) if e.get("stage") == "ready" and same_qa(e, a.qa)
                         and e.get("published")), None)
            if prev:
                entry["published"] = prev["published"]
            elif pending_publish(sha, a.qa):
                entry["published"] = [pending_publish(sha, a.qa)]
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
                    qa_files = set(git("diff", "--name-only", base, old).splitlines())
            except Exception:
                pass
            since = set(git("diff", "--name-only", old, sha).splitlines())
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
