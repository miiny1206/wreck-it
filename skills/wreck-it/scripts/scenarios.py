#!/usr/bin/env python3
"""Reusable test scenarios: one goal-based user journey per file, reused by every ticket that passes through it.

  scenarios.py list  [--variant V]                     scenarios with their entry and checkpoint count
  scenarios.py pick  <base> <head> [--variant V] [--tickets ABC-12,ABC-30]
        run in the repo. Maps every file changed in base..head to the scenarios whose `touches:` globs match it, and
        each file to the tickets whose commits changed it (ticket ids from commit subjects). Prints the batch's
        scenario set (markdown, for plan.md), then the files no scenario passes: each one needs a new checkpoint
        or a new scenario before the run, so the library grows with every ticket.
  scenarios.py log   <S-id> --variant V --sha <sha> --tickets ABC-12,ABC-30 --result "iOS Pass, Android Fail C3"
        appends a line to the scenario's `## Runs` after the verifier ran it.

A variant is one build of a multi-tenant codebase (a brand, a white-label app, a site); a single-app repo uses only
_all/. Library: $WRECKIT_SCENARIOS, else ~/.claude/test-sessions/<repo>/scenarios/, holding <variant>/S<n>-<slug>.md
plus _all/ for journeys every variant shares. <repo> = basename of the main checkout. Variant directories in the
code are found with $WRECKIT_VARIANT_DIR_RE (default `(?:brands|variants|tenants)/([^/]+)/`); files under another
variant are skipped. See ../scenarios-example/ for the file format:

  ---
  id: S2
  title: Returning shopper buys a size
  entry: app icon, cold start, signed out, onboarding done
  touches:
    - src/screens/search/**
  ---

then free text: Goal, Steps, `## Checkpoints` (`- C1 <what a customer sees> (source)`), `## Runs`.
"""
import argparse
import datetime as dt
import fnmatch
import glob
import os
import re
import subprocess
import sys


def repo_root():
    try:
        return subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        sys.exit("run scenarios.py inside the repo")


def lib_dir(repo):
    # A worktree's toplevel is named after the worktree, not the repo: use the main checkout's name.
    try:
        common = subprocess.check_output(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                         text=True, stderr=subprocess.DEVNULL).strip()
        name = os.path.basename(os.path.dirname(common)) if os.path.basename(common) == ".git" else os.path.basename(repo)
    except Exception:
        name = os.path.basename(repo)
    return os.path.expanduser(os.environ.get("WRECKIT_SCENARIOS") or f"~/.claude/test-sessions/{name}/scenarios")


def parse(path):
    text = open(path, errors="ignore").read()
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        sys.exit(f"{path}: no front matter (--- id/title/entry/touches ---)")
    meta, key = {"touches": []}, None
    for line in m.group(1).splitlines():
        item = re.match(r"\s+-\s+(.+)", line)
        if item and key:
            meta.setdefault(key, []).append(item.group(1).strip().strip("'\""))
            continue
        kv = re.match(r"(\w+):\s*(.*)", line)
        if kv:
            key, val = kv.group(1), kv.group(2).strip()
            meta[key] = val if val else []
    meta["path"] = path
    meta["checkpoints"] = re.findall(r"^-\s+(C\d+)\b", text, re.M)
    if not meta.get("id") or not meta["touches"]:
        sys.exit(f"{path}: front matter needs id and touches")
    return meta


def load(repo, variant):
    root = lib_dir(repo)
    dirs = [os.path.join(root, "_all")] + ([os.path.join(root, variant)] if variant else
                                           [d for d in glob.glob(os.path.join(root, "*")) if not d.endswith("_all")])
    out = []
    for d in dirs:
        for f in sorted(glob.glob(os.path.join(d, "[A-Z][0-9]*.md"))):
            s = parse(f)
            s["variant"] = os.path.basename(d)
            out.append(s)
    return out


def match(path, pattern):
    """Glob with ** across directories; a pattern without a slash matches the file name anywhere."""
    if "/" not in pattern:
        return fnmatch.fnmatch(os.path.basename(path), pattern)
    rx = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return re.fullmatch(rx, path) is not None


def file_tickets(base, head):
    """file -> ticket ids, from the subjects of the commits in base..head that changed it."""
    log = subprocess.check_output(["git", "log", "--no-merges", "--format=@@%s", "--name-only", f"{base}..{head}"], text=True)
    out, cur = {}, set()
    for line in log.splitlines():
        if line.startswith("@@"):
            cur = {t.upper() for t in re.findall(r"\b[A-Za-z]{2,10}-\d+\b", line[2:])}
        elif line.strip():
            out.setdefault(line.strip(), set()).update(cur)
    return out


IGNORE = re.compile(r"\.(md|txt|snap)$|(^|/)(__tests__|docs?|e2e|tests?|jest)/|\.(test|spec|stories)\.[jt]sx?$|"
                    r"(^|/)(jest\.config|\.gitignore|\.eslintrc|tsconfig)")
INFRA = re.compile(r"(^|/)(ios|android)/|\.(gradle|kts|pbxproj|plist|podspec|swift|kt|java|m|mm|sh|cjs|mjs)$|(^|/)(plugins|scripts|patches)/|"
                   r"(^|/)(package\.json|bun\.lock|eas\.json|app\.config\.[jt]s|metro\.config\.js|babel\.config\.js|"
                   r"react-native\.config\.js|expo-module\.config\.json|Dockerfile|.*\.tf)$|\.gitlab-ci|\.github/|(^|/)modules/[^/]+/(ios|android)/")
VARIANT_DIR = re.compile(os.environ.get("WRECKIT_VARIANT_DIR_RE", r"(?:brands|variants|tenants)/([^/]+)/"))


def sid_key(sid):
    return (not sid.upper().startswith("S"), int(re.sub(r"\D", "", sid) or 0))


def cmd_pick(a):
    repo = repo_root()
    names = subprocess.check_output(["git", "diff", "--name-only", a.base, a.head], text=True, cwd=repo).split()
    names = [n for n in names if not IGNORE.search(n)]
    lib = load(repo, a.variant)
    if not lib:
        sys.exit(f"no scenarios under {lib_dir(repo)}/{a.variant or '*'}: seed the library first (wreck-it, Scenario library)")
    ft = file_tickets(a.base, a.head)
    want = {t.upper() for t in re.split(r"[,\s]+", a.tickets or "") if t}
    hits, uncovered, infra, other = {}, [], [], []
    for n in names:
        b = VARIANT_DIR.search(n)
        if a.variant and b and b.group(1) not in (a.variant, "shared"):
            other.append(n)
            continue
        sc = [s for s in lib if any(match(n, p) for p in s["touches"])]
        for s in sc:
            hits.setdefault(s["id"], (s, []))[1].append(n)
        if not sc:
            (infra if INFRA.search(n) else uncovered).append(n)
    print(f"# Scenario pick {a.base}..{a.head} ({len(names)} code files, {len(lib)} scenarios)\n")
    print("| Scenario | Variant | Entry | Checkpoints | Changed files it passes | Tickets |")
    print("|---|---|---|---|---|---|")
    for sid, (s, files) in sorted(hits.items(), key=lambda x: sid_key(x[0])):
        tks = sorted(set().union(*[ft.get(f, set()) for f in files]))
        short = ", ".join(os.path.basename(f) for f in files[:4]) + (f" +{len(files) - 4}" if len(files) > 4 else "")
        print(f"| {sid} {s.get('title', '')} | {s['variant']} | {s.get('entry', '')} | {len(s['checkpoints'])} | {short} | {', '.join(tks) or '-'} |")
    always = [s for s in lib if str(s.get("always", "")).lower() in ("yes", "true", "1")]
    extra = [s["id"] for s in always if s["id"] not in hits]
    if extra:
        print(f"\nAlways run (smoke, `always: yes`): {', '.join(extra)}")
    if uncovered:
        print("\n## Not covered by any scenario: add a checkpoint (or a scenario) before the run")
        for n in uncovered:
            print(f"- {n}  ({', '.join(sorted(ft.get(n, set()))) or 'no ticket in commit subject'})")
    if infra:
        print(f"\n## Build / native / CI files ({len(infra)}): no journey of their own. They set the channel (verdict.py channel), "
              "go in the Build row, and get an Impact row when they change runtime behaviour")
        for n in infra[:25]:
            print(f"- {n}  ({', '.join(sorted(ft.get(n, set()))) or '-'})")
        if len(infra) > 25:
            print(f"- … +{len(infra) - 25}")
    if other:
        print(f"\nOther variants' files skipped ({len(other)}): " + ", ".join(sorted({VARIANT_DIR.search(n).group(1) for n in other})))
    tick = sorted(set().union(*ft.values())) if ft else []
    lost = sorted(want - set(tick))
    if lost:
        print(f"\nTickets in --tickets with no commit in the range: {lost} (wrong range, or the commits don't name them)")
    ids = sorted(set(hits) | set(extra), key=sid_key)
    print(f"\nverdict.py write ... --scenarios {','.join(ids)}" + (f" --tickets {','.join(sorted(want or set(tick)))}:<kind>" if (want or tick) else ""))


def cmd_list(a):
    repo = repo_root()
    for s in load(repo, a.variant):
        print(f"{s['id']:4} {s['variant']:18} {s.get('title', '')}  [{len(s['checkpoints'])} checkpoints, {len(s['touches'])} globs]  {s['path']}")


def cmd_log(a):
    repo = repo_root()
    s = next((x for x in load(repo, a.variant) if x["id"].upper() == a.sid.upper()), None)
    if not s:
        sys.exit(f"no scenario {a.sid} for variant {a.variant or '_all'}")
    text = open(s["path"]).read()
    line = f"- {dt.date.today().isoformat()} {a.sha[:10]} {a.tickets}: {a.result}"
    text = text.rstrip() + ("\n" if "## Runs" in text else "\n\n## Runs\n") + line + "\n"
    open(s["path"], "w").write(text)
    print(f"{s['path']}: {line}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick")
    p.add_argument("base")
    p.add_argument("head")
    p.add_argument("--variant", "--brand", dest="variant", default="")
    p.add_argument("--tickets", default="")
    l = sub.add_parser("list")
    l.add_argument("--variant", "--brand", dest="variant", default="")
    g = sub.add_parser("log")
    g.add_argument("sid")
    g.add_argument("--variant", "--brand", dest="variant", default="")
    g.add_argument("--sha", required=True)
    g.add_argument("--tickets", default="")
    g.add_argument("--result", required=True)
    a = ap.parse_args()
    {"pick": cmd_pick, "list": cmd_list, "log": cmd_log}[a.cmd](a)


if __name__ == "__main__":
    main()
