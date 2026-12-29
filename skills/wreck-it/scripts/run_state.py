"""What the evidence scripts (grid.py, film.py) read from the run they shoot for: the qa.json above the evidence
folder. A shot older than build.commit, or labelled with another build, is refused when the page or clip is made,
not an hour later at the gate. Without a qa.json (a hunt, a try-out) nothing is refused."""
import importlib.util
import os

HERE = os.path.dirname(os.path.realpath(__file__))
_gate = None


def gate():
    """verdict.py as a module: the build and proof rules live there only."""
    global _gate
    if _gate is None:
        p = os.path.join(HERE, "..", "..", "verify-gate", "scripts", "verdict.py")
        if not os.path.exists(p):
            return None
        spec = importlib.util.spec_from_file_location("wreckit_verdict", os.path.realpath(p))
        _gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_gate)
    return _gate


def find_qa(d):
    """The nearest qa.json at or above the evidence folder, up to 6 levels."""
    d = os.path.realpath(d)
    for _ in range(7):
        p = os.path.join(d, "qa.json")
        if os.path.isfile(p):
            return p
        up = os.path.dirname(d)
        if up == d or d == os.path.realpath(os.path.expanduser("~")):
            return None
        d = up
    return None


def load(d):
    p, g = find_qa(d), gate()
    if not (p and g):
        return None
    try:
        return g.load_qa(p)
    except (OSError, ValueError):
        return None


def too_old(d, at):
    """Why a shot taken at `at` can not show build.commit, or None: it was taken before that commit was made."""
    qa = load(d)
    made = gate().commit_time(qa) if qa else 0
    return (f"shot before build.commit {qa['build']['commit'][:10]} was made, so it shows older code: shoot it again "
            f"on the build (the bug on base goes in with --before)") if made and at and at < made else None


def case_of(d, case):
    qa = load(d)
    return next((c for c in (qa or {}).get("cases", []) if c.get("id") == case), {})


def build_text(d):
    """The build line every grid and clip carries, from qa.json: version, OTA or build id, commit."""
    qa = load(d)
    b = (qa or {}).get("build") or {}
    if not b.get("commit"):
        return ""
    refs = gate().ota_refs(b)
    ref = ", ".join(v if k == "*" else f"{k} {v}" for k, v in refs.items())
    kind = "OTA" if b.get("channel") == "ota" else str(b.get("channel") or "")
    return ", ".join(x for x in [str(b.get("version") or ""), f"{kind} {ref}".strip(), f"commit {b['commit'][:10]}"] if x)


def wrong_build(d, case, text):
    qa = load(d)
    if not qa:
        return None
    bad = gate().build_named(qa, text, case_of(d, case))
    return bad and f"--build '{text}' {bad}. Leave --build out: it is filled from qa.json"
