#!/usr/bin/env python3
"""The gate. Reads qa.json (the one file a wreck-it run fills), checks it like a script, not like a
reviewer, and records a verdict per commit that merge and ticket hooks can ask about.

  verdict.py prove  <qa.json>                        in a throwaway worktree of build.commit: proof.setup, proof.command,
                                                     each repro on head and on base; writes proof.log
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
    same = b.get("same_as") or {}
    if b.get("channel") == "local" and not str(same.get("env_compare", "")).upper().startswith("SAME"):
        steps.append("writer: env_compare.py <local env> cmd:<CI env pull> must print SAME before any clip")
    if b.get("channel") == "local" and str(same.get("compare", "")).upper() != "SAME":
        steps.append("writer: build_compare.py <QA artifact> <local release build> must print SAME before any clip")
    split = batch_split(qa)
    if split:
        steps.insert(0, split)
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
        if not TICKET.match(str(s.get("ticket", ""))):
            out.append(f"side defect '{s.get('what')}' has no ticket id; create one before handoff")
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


def prove(qa, pr, log):
    cwd = pr.get("cwd") or os.getcwd()
    top = git("rev-parse", "--show-toplevel", cwd=cwd)
    rel_cwd = os.path.relpath(os.path.realpath(cwd), os.path.realpath(top))
    want = (qa.get("build") or {}).get("commit") or "HEAD"
    sha = full_sha(want, cwd=top)
    import shlex
    real_top = os.path.realpath(top)
    for cmd in [pr.get("setup", ""), pr["command"]] + [x.get("command", "") for x in pr.get("repro", [])]:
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
        rc, out = run(pr["command"])
        lines, rep_ok = repro_on_base(qa, pr, wt, rel_cwd, run)
    finally:
        wt.close()
    with open(log, "w") as f:
        f.write(f"sha={sha}\nexit={rc}\nisolated=worktree\nwreckit={skill_version()}\nseconds={time.time() - t:.0f}\n"
                f"cloned={','.join(wt.cloned)}\ncommand={pr['command']}\n" +
                "".join(l for l in lines if l.startswith("repro\t")) + setup +
                f"---- output\n{out}\n" + "".join(l for l in lines if not l.startswith("repro\t")))
    print(f"{log}: exit {rc} at {sha[:10]} ({time.time() - t:.0f}s, isolated worktree)" +
          "".join(f"\n  {l.split(chr(9))[3].strip()}: base {l.split(chr(9))[1]}, head {l.split(chr(9))[2]}"
                  for l in lines if l.startswith("repro\t")))
    sys.exit(rc or (0 if rep_ok else 3))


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
        top = vload(sha)
        e = ready_record(top, a.qa)
        if not e:
            sys.exit(f"no ready PASS from {a.qa} on {sha[:10]}: `shipped` only marks a verified build as out")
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
        prove(qa, pr, rel(qa, pr.get("log", "proof.log")))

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
        if entry["verdict"] == "PASS" and a.stage == "ready":  # same sha, same build: a re-record stays shipped
            prev = next((e for e in records(vload(sha)) if e.get("stage") == "ready" and same_qa(e, a.qa)
                         and e.get("published")), None)
            if prev:
                entry["published"] = prev["published"]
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
