#!/usr/bin/env python3
"""Render what QA reads from qa.json: a report page (html-kit v2) and the ticket comment.

  report.py html    <qa.json> [--out report.html]     the report in tabs: the numbers that prove the work first, then
                                                     screens (before, after, design), tests by technique, risks, QA
  report.py comment <qa.json> [--ticket APP-1] [--status "Ready for Test"] [--out comment.md]
                                                     user story, before and after, what QA does, evidence, risks; it
                                                     prints the sentences to rewrite before posting
  report.py mr      <qa.json> [--ticket APP-1] [--out mr.md]   the merge request description: what changed and why,
                                                     how it was tested, risks, report link and rollout
  report.py links   <qa.json> --set <CASE>-<platform>=<url> ...   store uploaded clip links in qa.json
  report.py publish <qa.json> --slug <prefix> [--visibility domain]
        uploads every grid page, clip and still, then the report, through $WRECKIT_PUBLISH (default ~/.config/wreck-it/publish.sh:
        `publish.sh <file> <slug> <visibility>` prints the link), stores the links, writes comment.md (comment-<ticket>.md each when there are several)

A clip cell shows its link once `links` has it, else the file name. "not filmed: <why>" is printed as
"not filmed" with the reason in the row's note, so QA sees at a glance which
platform has a video and why the other one does not.
"""
import argparse
import base64
import glob
import hashlib
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

NOT_FILMED = re.compile(r"^not filmed\s*[:(—-]\s*(.*?)\)?$", re.I)
E = html.escape




def before_src(qa, c):
    return qa.get("links", {}).get(f"{c['id']}-before") or c.get("before", "")



def ref_text(b):
    """build.ref for people: a string as it is, a per-platform object as "ios <id>, android <id>"."""
    r = b.get("ref", "")
    return ", ".join(f"{k} {v}" for k, v in r.items()) if isinstance(r, dict) else str(r or "")



def build_text(b):
    """The build in words: version, channel and what names it (the update or build QA installs, else the commit)."""
    name = ref_text(b) or (f"commit {str(b['commit'])[:10]}" if b.get("commit") else "")
    inside = " ".join(x for x in [str(b.get("channel") or ""), name] if x)
    return f"{b.get('version', '')} ({inside})" if inside else str(b.get("version", ""))


def named(text, ids):
    """The ids a text names as whole words: "HT-1." and "HT-1/HT-2" name HT-1, "HT-10" does not."""
    return {i for i in ids if i and re.search(rf"(?<![\w-]){re.escape(str(i))}(?![\w-])", str(text))}


def gate_status(qa, tickets=()):
    """How the comment opens: "Ready for Test" only when the gate's last ready record of this run passed for
    these tickets, or the user waived the gate for them."""
    want = {str(t).lstrip("#") for t in tickets}
    d = os.path.expanduser(os.environ.get("WRECKIT_VERDICTS", "~/.claude/verdicts"))
    sha, last = str((qa.get("build") or {}).get("commit") or ""), None
    for f in glob.glob(os.path.join(d, glob.escape(sha) + "*.json")) if len(sha) >= 7 else []:
        try:
            e = json.load(open(f))
        except (OSError, ValueError):
            continue
        for r in [e] + e.get("history", [])[::-1]:
            have = {str(t).lstrip("#") for t in r.get("tickets") or []}
            if have and not want <= have:
                continue
            # a waiver is of the commit: it names no qa.json
            if r.get("verdict") == "WAIVED" or (r.get("stage") in ("ready", "release") and r.get("qa")
                                                and os.path.realpath(r["qa"]) == os.path.realpath(qa["_path"])):
                last = r
                break
    return "Ready for Test" if last and last.get("verdict") in ("PASS", "WAIVED") else "Draft, not ready for test yet"


def _kit_url():
    """html-kit base URL: $WRECKIT_KIT_URL, else "kit_url" in ~/.config/wreck-it/config.json."""
    url = os.environ.get("WRECKIT_KIT_URL")
    if not url:
        try:
            url = json.load(open(os.path.expanduser("~/.config/wreck-it/config.json"))).get("kit_url")
        except Exception:
            url = None
    if not url:
        sys.exit("set kit_url in ~/.config/wreck-it/config.json (or $WRECKIT_KIT_URL): the html-kit v2 base URL")
    return url.rstrip("/")


def _config(key, default=None):
    """A key of ~/.config/wreck-it/config.json, or default."""
    try:
        return json.load(open(os.path.expanduser("~/.config/wreck-it/config.json"))).get(key, default)
    except Exception:
        return default


def _levels():
    """The team's check levels (config.json `levels`, inline or a file next to it), for their labels."""
    lv = _config("levels")
    if isinstance(lv, str):
        p = os.path.expanduser(lv)
        p = p if os.path.isabs(p) else os.path.join(os.path.expanduser("~/.config/wreck-it"), lv)
        try:
            lv = json.load(open(p))
        except Exception:
            lv = None
    return lv or {}


def level_label(level):
    spec = _levels().get("levels", {}).get(level) or {}
    return spec.get("label") or str(level).capitalize()


def checklist_lines(qa, t, short=False):
    """Each checklist answer in screen words: '<item>: ✅ (C2)', '<item>: by hand (HT-1)' for what a person still has
    to do, or '<item>: N/A (why)'. `short` counts the N/A items instead: their reasons are in the report."""
    hands = {str(h["id"]) for h in (qa.get("qa") or {}).get("hand_tests") or [] if h.get("id")}
    none = 0
    items = _levels().get("items", {})
    out = []
    for k, v in (t.get("checklist") or {}).items():
        v = str(v).strip()
        label = items.get(k, k)
        m = re.match(r"(?i)^n/?a\s*[:(—-]\s*(.*?)\)?$", v)
        if m:
            none += 1
            if not short:
                out.append(f"{label}: N/A ({m.group(1)})")
        else:
            rest = re.sub(r"(?i)^(pass|hand)\s*[:—-]?\s*", "", v)
            mark = ("by hand" if re.match(r"(?i)hand\b", v) or named(rest, hands) else
                    "✅" if re.match(r"(?i)pass\b", v) else "not answered")
            out.append(f"{label}: {mark}" + (f" ({rest})" if rest else ""))
    if short and none:
        out.append(f"{none} more do{'es' if none == 1 else ''} not apply, reasons in the report")
    return out


def grid_record(qa, c):
    """The grid.py record of a case, or {}."""
    v = c.get("grid")
    if not v:
        return {}
    p = v if os.path.isabs(v) else os.path.join(os.path.dirname(qa["_path"]), v)
    try:
        r = json.load(open(p))
        r["_page"] = os.path.join(os.path.dirname(p), r.get("page", ""))
        return r
    except Exception:
        return {}


def grid_label(g):
    n = len(g.get("rows", []))
    d = len(g.get("devices", []))
    return f"screenshots: {n} state{'s' if n != 1 else ''} × {d} device{'s' if d != 1 else ''}"


def grid_cell(qa, c):
    """The grid in a case row: its uploaded page, opened in a new tab, or its file name before publish."""
    g = grid_record(qa, c)
    if not g:
        return "—"
    url = qa.get("links", {}).get(f"{c['id']}-grid")
    if url:
        return f'▶ <a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">{html.escape(grid_label(g))}</a>'
    return f"{os.path.basename(g.get('_page', ''))} (not uploaded)"


def clip_cell(label, url):
    """A clip in the comment's case table. "comment_clips": "link" in config.json gives a link that opens
    the video in a new tab: an HTML anchor (the tracker's markdown links get target=_top) with text before
    it, so the link is not alone in its cell and the tracker does not turn it into a player. Default
    ("inline"): an attachment link alone in its cell, which plays inline."""
    if _config("comment_clips", "inline") == "link":
        return f'▶ <a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">{html.escape(label)}</a>'
    return f"![{label}]({url})" if url.startswith("/api/") else f"[video]({url})"


def load(p):
    qa = json.load(open(p))
    qa["_path"] = os.path.abspath(p)
    return qa


def cell(qa, c, plat):
    v = c.get(plat, "")
    m = NOT_FILMED.match(v or "")
    if m:
        return None, m.group(1)
    link = qa.get("links", {}).get(f"{c['id']}-{plat}")
    return (link or v), None


def still_key(c, i):
    return f"{c['id']}-still{i + 1}"


def still_src(qa, c, i, st):
    """A still's uploaded link once publish stored it, else its own `src`."""
    return qa.get("links", {}).get(still_key(c, i)) or st.get("src", "")


def tickets_of(qa, ticket):
    ts = qa.get("tickets", [])
    return [t for t in ts if not ticket or t["id"] == ticket]


def cases_of(qa, ticket):
    one = len(qa.get("tickets", [])) == 1
    return [c for c in qa.get("cases", []) if not ticket or one or c.get("ticket") == ticket]


def for_ticket(ticket):
    """Items tagged with another ticket are dropped; untagged items concern every ticket. A technique may
    list several tickets in `tickets`."""
    def mine(x):
        if not ticket:
            return True
        tags = ([x["ticket"]] if x.get("ticket") else []) + list(x.get("tickets") or [])
        return not tags or ticket in tags
    return mine


AUDIENCES = ("qa", "product", "dev", "customer")


def audience(x):
    """Who a question is for. Only `qa` questions go in the ticket comment; the rest go to their owner and
    the report. A question without an audience is treated as not for QA."""
    return str(x.get("audience", "")).lower()


def plats(qa):
    return qa.get("platforms", ["ios", "android"])


PLAT = {"ios": "iOS", "android": "Android", "web": "Web", "api": "API", "desktop": "Desktop"}


def counts(qa, cases):
    filmed = sum(1 for c in cases for p in plats(qa) if cell(qa, c, p)[0])
    passed = sum(1 for c in cases if str(c.get("result", "")).lower().startswith("pass"))
    return filmed, passed


def design_state(qa, ts):
    """What design_check.py found: (rows of [ticket, screen, design, app, why], texts the same, texts compared). Every
    difference is a row, whatever its reason; a kind of text with one reason (`match`) is one row."""
    import design_check as D
    rows, same, total = {}, 0, 0
    for t in ts:
        try:
            rec = json.load(open(D.record_path(qa, t)))
        except (OSError, ValueError):
            continue
        same += sum(s["same"] for s in rec["screens"] if s["shot"])
        total += sum(s["texts"] for s in rec["screens"] if s["shot"])
        for x in rec["differences"]:
            why, kind = D.reason(t, x["text"])
            r = rows.setdefault((t["id"], x["row"], kind or x["text"]), [t["id"], x["row"], x["text"], x["app"] or "Not on the screen", why or "No reason given", set()])
            r[5].add(x["text"])
        for s in rec["screens"]:
            why = D.skipped(t).get(s["id"])
            if not s["shot"]:
                rows[(t["id"], s["id"])] = [t["id"], s["name"], "The whole screen" + (f", \"{s['first']}\"" if s["first"] else ""), "Not shot", why or "No reason given", set()]
    return [r[:2] + [r[2] + (f" and {len(r[5]) - 1} more like it" if len(r[5]) > 1 else "")] + r[3:5] for r in rows.values()], same, total


# ---------------------------------------------------------------- html
def table(headers, rows):
    prim = ' listSlot="primary"'
    h = "".join(f'<x-table-header{prim if i == 0 else ""}>{E(x)}</x-table-header>' for i, x in enumerate(headers))
    body = "".join("<x-table-row>" + "".join(f"<x-table-cell>{c}</x-table-cell>" for c in r) + "</x-table-row>"
                   for r in rows)
    return f"<x-table><x-table-header-row>{h}</x-table-header-row><x-table-body>{body}</x-table-body></x-table>"


def short_result(result):
    """The verdict without its reason: "BLOCKED: no test order" is "Blocked"."""
    r = re.split(r"[:(]", str(result or "No result"))[0].strip()
    return r[:1].upper() + r[1:].lower()


def result_reason(result):
    r = str(result or "")
    m = re.match(r"[^:(]*[:(]\s*(.*)$", r, re.S)
    return (m.group(1)[:-1] if m and r.rstrip().endswith(")") and "(" in r[:m.start(1)] else m.group(1)).strip() if m else ""


def chip(result):
    r = str(result).lower()
    tone = "success" if r == "pass" else "warning" if r.startswith("pass") else "danger"
    why = result_reason(result)
    return f'<x-chip tone="{tone}">{E(short_result(result))}</x-chip>' + (f'<br><x-text color="muted" size="sm">{E(why)}</x-text>' if why else "")


# name in qa.json: (full name, what it does in one line, what one run is)
TECHNIQUES = {
    "example": ("Example-based test", "Fixed inputs with a known answer", "cases"),
    "property": ("Property-based test", "Random inputs; one rule must hold for all of them", "random inputs"),
    "fuzz": ("Fuzz test", "Broken and hostile inputs; nothing may crash or leak", "inputs"),
    "model": ("Model-based test", "Random orders of actions, compared with a simple model of the feature", "action sequences"),
    "simulation": ("Deterministic simulation", "The real code on a fake clock and network, a new timing per seed", "seeds"),
    "metamorphic": ("Metamorphic test", "Change the input in a known way; the output must change with it", "input pairs"),
    "golden": ("Golden master test", "Output compared with a recorded good copy", "outputs"),
    "contract": ("Contract test", "Every answer the other system can give, played back to the app", "answers"),
    "differential": ("Differential test", "Old and new code get the same input; the answers must match", "comparisons"),
    "shadow": ("Shadow test", "The new code runs beside the old on real traffic, unseen by users", "requests"),
    "chaos": ("Fault injection (chaos test)", "Network, disk or process fails on purpose", "faults"),
    "authz": ("Access matrix test", "Every role asks for every route; the wrong role is refused", "requests"),
    "load": ("Load test", "Many users at once, with a limit on time and errors", "requests"),
    "mutation": ("Mutation test", "Small bugs are put in the code; a good test suite catches each one", "mutants"),
}
SEARCHING = ("property", "fuzz", "model", "simulation", "metamorphic", "differential")  # inputs nobody typed


def tech(name):
    n = str(name or "").strip().lower()
    return TECHNIQUES.get(n) or TECHNIQUES.get(re.sub(r"[ -]?(based|test(ing)?s?)$", "", n)) or (str(name).capitalize() + " test", "", "runs")


def num(v):
    try:
        return int(float(v or 0))
    except (TypeError, ValueError):
        return 0


def by_technique(qa, mine):
    """{technique: {"runs": total, "tests": how many, "found": [...]}} in the order of the file."""
    out = {}
    for x in [x for x in (qa.get("proof") or {}).get("techniques") or [] if mine(x)]:
        e = out.setdefault(str(x.get("name", "")).strip().lower(), {"runs": 0, "tests": 0, "found": []})
        e["runs"] += num(x.get("runs")) or num(x.get("denied"))
        e["tests"] += 1
        e["found"] += [x["found"]] if x.get("found") else []
    return out


def mutants(qa):
    mu = (qa.get("proof") or {}).get("mutation") or {}
    total = num(mu.get("total") or mu.get("mutants"))
    return (num(mu.get("killed")), total, mu) if total else (0, 0, mu)


def repro_state(qa, mine):
    """(shown red on base and green on the fix by `prove`, listed in qa.json)."""
    reps = [r for r in (qa.get("proof") or {}).get("repro") or [] if mine(r)]
    ran = proof_head(qa)[1]
    return sum(1 for r in reps if ran.get(r.get("command")) == ("fail", "pass")), len(reps)


def kpis(items):
    """Tiles in rows of at most six and never a lonely one in the last row."""
    rows = []
    while items:
        n = len(items) if len(items) <= 5 else 3 if len(items) in (6, 7) and len(items) - 3 >= 3 else 4 if len(items) % 5 == 1 else 5
        rows.append(items[:n])
        items = items[n:]
    return "".join("<x-kpi-group>" + "".join(
        f'<x-kpi heading="{E(h)}" value="{E(v)}">{E(foot)}</x-kpi>' for h, v, foot in r) + "</x-kpi-group>" for r in rows)


def proof_numbers(qa, cases, mine):
    """The figures that show the work, machine tests first. Nothing that did not run gets a tile."""
    T = by_technique(qa, mine)
    out = []
    red, listed = repro_state(qa, mine)
    if listed:
        out.append(("Repro tests", f"{red}/{listed}" if red != listed else str(red), "red before the fix, green after"))
    killed, total, mu = mutants(qa)
    for n, e in T.items():
        if n == "mutation" and total:
            continue  # the tile below has the count
        name, _, unit = tech(n)
        tests = f"{e['tests']} test{'s' if e['tests'] != 1 else ''}"
        if e["runs"] > 1:
            out.append((name, f"{e['runs']:,}", f"{unit} in {tests}"))
        else:
            out.append((name, str(e["tests"]), tests))
    if total:
        out.append(("Mutants killed", f"{killed}/{total}", f"{100 * killed / total:.0f}% of the planted bugs caught"))
    if (qa.get("proof") or {}).get("suites"):
        m = re.search(r"\d[\d,.]*\s*/\s*\d[\d,.]*|\d[\d,.]*", str(qa["proof"]["suites"]))
        out.append(("Test suite", m.group(0).replace(" ", "") if m else "ran", str(qa["proof"]["suites"])[:60]))
    return out


def device_numbers(qa, cases, ts=()):
    filmed, passed = counts(qa, cases)
    shots = sum(num(grid_record(qa, c).get("shots")) for c in cases)
    _, same, total = design_state(qa, ts)
    devs = {d for c in cases for d in grid_record(qa, c).get("devices") or []}
    out = [("Cases passed", f"{passed}/{len(cases)}", "on a release build")] if cases else []
    if shots:
        out.append(("Screenshots", f"{shots:,}", f"{len(devs)} device{'s' if len(devs) != 1 else ''}"))
    if total:
        out.append(("Texts as in the design", f"{same}/{total}", "read off the screenshots"))
    if filmed:
        out.append(("Videos", str(filmed), " and ".join(PLAT.get(p, p) for p in plats(qa))))
    bf = qa.get("bugs_found") or []
    if bf:
        fixed = sum(1 for x in bf if str(x.get("status", "")).lower().startswith("fixed"))
        out.append(("Bugs found while testing", str(len(bf)), f"{fixed} fixed"))
    return out


def user_rows(t, qa):
    """[(where, before, after)] a user sees. Without user_sees, what the changes say a user notices, no before."""
    rows = [(str(r.get("where") or ""), str(r.get("before") or ""), str(r.get("after") or "")) for r in t.get("user_sees") or []]
    if rows:
        return rows
    mine = for_ticket(t["id"])
    return [(str(c.get("area") or ""), "", str(c["behavior_change"])) for c in qa.get("changes") or []
            if mine(c) and c.get("behavior_change") and not str(c["behavior_change"]).lower().startswith("none")]


def pictures(qa, c):
    """What stands in the report for a case: before, after and design of the state that has most of them on one
    device; without any of those, the last screen (where the steps end) of up to three devices. A grid made by an older grid.py is
    read from its shots file."""
    g = grid_record(qa, c)
    if not g:
        return []
    d = os.path.dirname(g["_page"])
    pics = g.get("pictures")
    if pics is None:
        try:
            pics = [json.loads(l) for l in open(os.path.join(d, c["id"] + ".shots.jsonl")) if l.strip()]
        except (OSError, ValueError):
            return []
    pics = [{**x, "side": x.get("side") or ("design" if x.get("platform") == "design" else "after"),
             "path": os.path.join(d, x.get("file", ""))} for x in pics]
    pics = [x for x in pics if os.path.isfile(x["path"])]
    best = []
    for r in dict.fromkeys(x["row"] for x in pics):
        for dev in dict.fromkeys(x["device"] for x in pics if x["row"] == r and x["side"] == "after"):
            here = [next((x for x in pics if x["row"] == r and x["side"] == k and (k == "design" or x["device"] == dev)), None)
                    for k in ("before", "after", "design")]
            here = [x for x in here if x]
            if len(here) > len(best):
                best = here
    if len(best) > 1:
        return best
    after = [x for x in pics if x["side"] == "after"]
    return [next(x for x in reversed(after) if x["device"] == dev) for dev in dict.fromkeys(x["device"] for x in after)][:3]


def link_or_name(v, text):
    return f'<x-link href="{E(v)}">{E(text)}</x-link>' if str(v).startswith(("http", "/api/")) else f"{E(text)} ({E(os.path.basename(str(v)))})"


def case_links(qa, c):
    """Every piece of evidence of a case, as links once it is uploaded."""
    out = []
    g = grid_record(qa, c)
    if g:
        out.append(link_or_name(qa.get("links", {}).get(f"{c['id']}-grid") or g.get("_page", ""), grid_label(g)))
    for p in plats(qa):
        v, why = cell(qa, c, p)
        if v:
            out.append(link_or_name(v, f"{PLAT.get(p, p)} video"))
        elif why and p not in (g.get("platforms") or []):
            out.append(E(f"{PLAT.get(p, p)} not filmed: {why}"))
    if before_src(qa, c):
        out.append(link_or_name(before_src(qa, c), "before the fix"))
    out += [link_or_name(still_src(qa, c, i, st), "close-up: " + st.get("caption", "")) for i, st in enumerate(c.get("stills", []))]
    if c.get("covered_by"):
        out.append(E(f"checked by {c['covered_by']}"))
    return out


CSS = """
.sides{display:grid;gap:var(--space-sm);align-items:start}
.shot{display:flex;flex-direction:column;gap:var(--space-xs)}
"""


def short_device(x):
    """A device label that fits over a small picture: its first two words, without a serial number."""
    words = [w for w in re.split(r"[\s,]+", re.sub(r"\(.*?\)", "", x["device"])) if len(w) > 1 and not re.fullmatch(r"(?=.*\d)[A-Z0-9]{8,}|\S*-\S*-\S*", w)]
    return " ".join(words[:2])[:18] or PLAT.get(x.get("platform"), "Screen")


def case_card(qa, c, tmp):
    import grid as G
    pics = pictures(qa, c)
    names = {"before": ("Before", "warning"), "after": ("After", "success"), "design": ("Design", "accent")}
    compares = len({x["side"] for x in pics}) > 1
    figs = []
    for x in pics:
        f, mime = G.shrink(x["path"], tmp, x.get("mark") or "", 760)
        label, tone_ = names[x["side"]] if compares else (short_device(x), "default")
        data = base64.b64encode(open(f, "rb").read()).decode()
        figs.append(f'<div class="shot"><div><x-chip size="sm" tone="{tone_}">{E(label)}</x-chip></div>'
                    f'<x-image frame loading="lazy" alt="{E(c["id"])}, {E(label)}" src="data:{mime};base64,{data}"></x-image></div>')
    notes = "".join(f'<x-text color="muted" size="sm">{E(n)}</x-text>' for n in [c.get("watch_note")] if n)
    pic = f'<div class="sides" style="grid-template-columns:repeat(3,minmax(0,1fr))">{"".join(figs)}</div>'
    links = " · ".join(case_links(qa, c))
    return (f'<x-card heading="{E(c["id"])}: {E(qa_text(c))}" description="Expected: {E(c.get("expected", ""))}">'
            f'<x-chip slot="title-end" size="sm" tone="{chip_tone(c.get("result"))}">{E(short_result(c.get("result")))}</x-chip>'
            f'<x-stack gap="sm">{pic}{notes}<x-text size="sm">{links}</x-text></x-stack></x-card>')


def screens_tab(qa, cases, ts):
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="report-")

    def group(cs):
        shown = [c for c in cs if pictures(qa, c)]
        rest = [c for c in cs if c not in shown]
        h = f'<x-grid columns="2" min="lg">{"".join(case_card(qa, c, tmp) for c in shown)}</x-grid>' if shown else ""
        if rest:
            h += table(["Case", "What it shows", "Result", "Evidence"],
                       [[E(c["id"]), f'{E(qa_text(c))}<br><x-text color="muted">Expected: {E(c.get("expected", ""))}</x-text>',
                         chip(c.get("result", "")), "<br>".join(case_links(qa, c)) or "In the machine tests"] for c in rest])
        return f'<x-stack gap="md">{h}</x-stack>'
    try:
        parts = [(t["id"], [c for c in cases if c.get("ticket") == t["id"]]) for t in ts] if len(ts) > 1 else []
        loose = [c for c in cases if c.get("ticket") not in {t["id"] for t in ts}] if parts else []
        parts = [x for x in parts + [("All tickets", loose)] if x[1]]
        if len(ts) < 2:  # one ticket: a tab per kind of case, so a tab holds a line or two of cards
            names = {"Repro": "Reported steps", "QA": "QA's cases", "Edge": "Risky cases", "Regression": "Other places", "Smoke": "Main journey",
                     "Machine": "Automated"}
            kinds = list(dict.fromkeys(str(c.get("kind") or "Other") for c in cases))
            parts = [(names.get(k, k), [c for c in cases if str(c.get("kind") or "Other") == k]) for k in kinds]
        if len(cases) <= 4 or len(parts) < 2:
            return group(cases)
        return '<x-tabs variant="secondary" accessibilityLabel="Cases">' + "".join(
            f'<x-tab heading="{E(n)}">{group(cs)}</x-tab>' for n, cs in parts) + "</x-tabs>"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def not_checked(qa, mine):
    """[(what, who, why)]: gaps by name. `not_checked`, plus platforms a case says it was not filmed on."""
    return [(str(n.get("what") or ""), str(n.get("who") or ""), str(n.get("why") or "")) for n in qa.get("not_checked") or [] if mine(n)]


def tests_tab(qa, mine):
    pr = qa.get("proof") or {}
    head, ran = proof_head(qa)
    T = by_technique(qa, mine)
    s = []
    rows = []
    killed, total, mu = mutants(qa)
    mut = []  # what the mutation entries say: told in the one row that has the count
    for x in [x for x in pr.get("techniques") or [] if mine(x)]:
        if total and str(x.get("name", "")).strip().lower() == "mutation":
            mut.append(x)
            continue
        name, does, unit = tech(x.get("name"))
        what = E(str(x.get("target") or ""))
        if x.get("against"):
            what += f"<br>{E('Compared with ' + str(x['against']))}"
        if x.get("roles"):
            what += f"<br>{E(str(len(x['roles'])) + ' roles, ' + str(x.get('routes', '?')) + ' routes, ' + str(x.get('denied', '?')) + ' refused')}"
        seed = f"<br><x-text color=\"muted\" size=\"sm\">Seed: {E(str(x['seed']))}</x-text>" if x.get("seed") not in (None, "") else ""
        rows.append([f'<x-text type="strong">{E(name)}</x-text><br><x-text color="muted" size="sm">{E(does)}</x-text>', what,
                     (f"{num(x['runs']):,} {E(unit)}" if num(x.get("runs")) else "1 run") + seed,
                     E(str(x["found"])) if x.get("found") else "Nothing found", chip(str(x.get("result", "")).capitalize())])
    if total:
        name, does, unit = tech("mutation")
        files = ", ".join(str(f) for f in mu.get("files") or [])
        rows.append([f'<x-text type="strong">{name}</x-text><br><x-text color="muted" size="sm">{does}</x-text>',
                     "<br>".join(E(w) for w in [(str(mu.get("tool") or "") + ": " + files)[:220].strip(": ")]
                                 + [str(x.get("target") or "") for x in mut] if w), f"{total:,} {unit}",
                     "<br>".join(E(w) for w in [f"{killed} killed, {total - killed} left"
                                               + (f": {mu['survivors_note']}" if mu.get("survivors_note") else "")]
                                 + [str(x.get("found") or "") for x in mut] if w),
                     chip("Pass" if not num(mu.get("survivors_unexplained")) else "Fail")])
    if rows:
        s.append('<x-section heading="Techniques">' + table(["Technique", "What it checked", "How much", "What it found", "Result"], rows))
        unused = [TECHNIQUES[k][0].lower() for k in ("property", "fuzz", "model", "simulation", "metamorphic", "contract",
                                                    "differential", "mutation") if k not in T and not (k == "mutation" and total)]
        why = pr.get("not_used") or {}
        if unused:
            s.append(f'<p><x-text color="muted">Not used in this run: {E(", ".join(unused))}.'
                     + "".join(f" {E(tech(k)[0])}: {E(str(v))}." for k, v in why.items()) + "</x-text></p>")
        s.append("</x-section>")
    elif pr.get("techniques_none"):
        s.append(f'<x-section heading="Techniques"><p>Repro and example tests only: {E(str(pr["techniques_none"]))}</p></x-section>')
    reps = [r for r in pr.get("repro") or [] if mine(r)]
    if reps:
        word = {"fail": chip_("Red", "danger"), "pass": chip_("Green", "success")}
        s.append('<x-section heading="Repro tests" description="The same test on the code before the fix and after it.">'
                 + table(["Ticket", "Test", "Before the fix", "After the fix"],
                         [[E(str(r.get("ticket") or "")), E(str(r.get("test") or r.get("command") or "")),
                           word.get((ran.get(r.get("command")) or ("", ""))[0], "Not run"),
                           word.get((ran.get(r.get("command")) or ("", ""))[1], "Not run")] for r in reps]) + "</x-section>")
    facts = [("Commit", str((qa.get("build") or {}).get("commit", ""))[:10]), ("Result", f"exit {head['exit']}" if head.get("exit") else "No recorded run"),
             ("Took", f"{num(head['seconds']) // 60} min {num(head['seconds']) % 60} s" if head.get("seconds") else ""),
             ("Suite", str(pr.get("suites") or "")), ("Tools", head.get("toolchain", ""))]
    cmd = f'<x-code-block language="sh">{E(str(pr["command"]))}</x-code-block>' if pr.get("command") else ""
    s.append('<x-section heading="How to run it again" description="Run by the verifier in a clean copy of the commit.">'
             + table(["What", "Value"], [[E(k), E(v)] for k, v in facts if v]) + cmd + "</x-section>")
    return "".join(s)


def chip_(text, tone_):
    return f'<x-chip tone="{tone_}" size="sm">{E(text)}</x-chip>'


def chip_tone(result):
    r = str(result or "").lower()
    return "success" if r == "pass" else "warning" if r.startswith("pass") else "danger"


SEV = {"high": "danger", "medium": "warning", "low": "default"}


def by_severity(risks):
    return sorted(risks, key=lambda r: ("high", "medium", "low").index(str(r.get("severity", "")).lower())
                  if str(r.get("severity", "")).lower() in SEV else 3)



def page(qa, ticket=None):
    """The report in tabs. A reader who opens only the first one sees the result, the figures behind it, what
    changed for the user and the worst risk; each other tab answers one question."""
    ts, cases, mine = tickets_of(qa, ticket), cases_of(qa, ticket), for_ticket(ticket)
    b, q = qa.get("build", {}), qa.get("qa", {})
    pr = qa.get("proof") or {}
    title = ts[0].get("title") and f"{ts[0]['id']}: {ts[0]['title']}" if len(ts) == 1 else f"QA report, {len(ts)} tickets"
    title = title or f"{ts[0]['id']}: QA report" if ts else "QA report"
    risks = by_severity([r for r in qa.get("risks") or [] if mine(r)])
    gaps = not_checked(qa, mine)
    _, passed = counts(qa, cases)
    good = passed == len(cases)
    T = by_technique(qa, mine)
    searched = sum(T[k]["runs"] for k in T if k in SEARCHING)
    lead = qa.get("headline", "") if not ticket or len(qa.get("tickets", [])) == 1 else (ts[0].get("summary") or qa.get("headline", ""))

    def long(head, heads, rows):
        """A table of a few rows stands open; a long one is folded, so the tab stays short."""
        if not rows:
            return ""
        if len(rows) <= 8:
            return part(head, table(heads, rows))
        return f'<x-accordion><x-accordion-item heading="{E(head)}: {len(rows)}">{table(heads, rows)}</x-accordion-item></x-accordion>'

    def part(head, body, desc="", count=""):
        return (f'<x-section heading="{E(head)}"' + (f' description="{E(desc)}"' if desc else "")
                + (f' count="{count}"' if count else "") + f">{body}</x-section>") if body else ""

    # ---- overview
    o = [kpis(proof_numbers(qa, cases, mine)), kpis(device_numbers(qa, cases, ts))]
    if searched:
        found = sum(len(T[k]["found"]) for k in T)
        o.append(f'<p>{searched:,} of these runs used inputs or timings the machine made up, not ones a person typed.'
                 + (f" They found {found} bug{'s' if found != 1 else ''}; the Tests tab names {'them' if found != 1 else 'it'}." if found else "") + "</p>")
    rows = []
    for t in ts:
        for where, before, after in user_rows(t, qa):
            rows.append(([E(t["id"])] if len(ts) > 1 else []) + [E(where), E(before) or "Not described", E(after)])
    if rows and all(r[-2] == "Not described" for r in rows):
        rows, heads = [r[:-2] + r[-1:] for r in rows], ["Where", "What a user sees now"]
    else:
        heads = ["Where", "Before", "After"]
    left = [c for c in cases if not str(c.get("result", "")).lower().startswith("pass")]
    opened = bool(risks or gaps or left)
    if opened:
        o.append(part("Still open", table(["Kind", "What", "Limited by, or who does it"],
                 [[chip_(short_result(c.get("result")), "danger"),
                   E(f"{c['id']}: {qa_text(c)}"), E(result_reason(c.get("result")) or "See Screens")]
                  for c in left]
                 + [[chip_(str(r.get("severity") or "not rated").capitalize() + " risk", SEV.get(str(r.get("severity", "")).lower(), "default")),
                   E(str(r.get("risk") or "")), E(str(r.get("mitigation") or "Nothing yet"))] for r in risks[:3]]
                 + [[chip_("Not checked", "warning"), E(w), E(f"{who}" + (f": {why}" if why else ""))] for w, who, why in gaps[:4]]),
                 desc=(f"The {min(3, len(risks))} highest of {len(risks)} risks; the rest are under Risks." if len(risks) > 3 else "")))

    story = "".join(f"<p>{E(t['story'])}</p>" for t in ts if t.get("story")) if len(ts) == 1 else ""
    heads = (["Ticket"] if len(ts) > 1 else []) + heads
    seen = part("What a user sees", story + (table(heads, rows) if rows else "")) if len(rows) <= 8 else long("What a user sees", heads, rows)
    o.insert(len(o) - 1 if opened and len(ts) == 1 else len(o), seen)  # one ticket: the change first; a batch: what is open first

    # ---- risks
    r_ = [part("Risks", table(["Risk", "Level", "What happens", "What limits it", "Shown by"],
                              [[E(str(x.get("risk") or "")), chip_(str(x.get("severity") or "not rated").capitalize(), SEV.get(str(x.get("severity", "")).lower(), "default")),
                                E(str(x.get("what") or "Not described")), E(str(x.get("mitigation") or "Nothing yet")), E(str(x.get("evidence") or "No evidence"))] for x in risks])
               if risks else "<p>No open risk found.</p>")]
    reg = [x for x in qa.get("regression") or [] if mine(x)]
    r_.append(part("Other places this code is used", (f"<p>{E(qa['regression_summary'])}</p>" if qa.get("regression_summary") else "")
                   + (table(["Shared code", "Effect"], [[E(x.get("code", "")), E(x.get("effect", ""))] for x in reg]) if reg else "")))
    blockers = [x for x in qa.get("release_blockers") or [] if mine(x)]
    r_.append(part("Before release", table(["To do", "Why"], [[E(x.get("item", "")), E(x.get("why", ""))] for x in blockers]) if blockers else ""))
    ro = rollout_lines(qa)
    r_.append(part("Rollout", "<ul>" + "".join(f"<li>{E(x)}</li>" for x in ro) + "</ul>" if ro else ""))
    side = [x for x in qa.get("side_defects") or [] if not ticket or x.get("for", ticket) == ticket]
    r_.append(long("Other defects seen", ["Defect", "Where it goes"],
              [[E(x.get("what", "")) + (" (was there before)" if x.get("pre_existing") else ""),
                E(x.get("ticket") or (f"fixed in {x['fixed_in']}" if x.get("fixed_in") else "No ticket yet"))] for x in side]))
    bf = [x for x in qa.get("bugs_found") or [] if mine(x)]
    r_.append(part("Bugs found while testing", table(["Bug", "Severity", "Status"],
              [[E(x.get("bug", "")), E(x.get("severity", "")), E(x.get("status", ""))] for x in bf]) if bf else ""))
    rv = qa.get("reviews") or []
    r_.append(part("Reviews", table(["Reviewer", "Verdict", "Main points now"],
              [[E(x.get("reviewer", "")), E(x.get("verdict", "")), E(x.get("points", ""))] for x in rv]) if rv else ""))

    # ---- QA
    hts = [h for h in q.get("hand_tests", []) if mine(h)]
    a_ = []
    facts = [("Build", b.get("qa_build") or build_text(b)),
             ("App", b.get("bundle", "")), ("Commit", str(b.get("commit", ""))[:10]),
             ("In this build", ", ".join(b.get("contains") or [])), ("Not in it", ", ".join(b.get("missing") or []))]
    a_.append(part("The build", table(["What", "Value"], [[E(k), E(v)] for k, v in facts if v])
                   + "".join(f"<p>{E(n)}</p>" for n in (b.get("notes") or []) + [x for x in (qa.get("video_note"), q.get("build_note")) if x])))
    st = setup_of(q, mine)
    a_.append(part("Before you start", "<ul>" + "".join(f"<li>{E(x)}</li>" for x in st) + "</ul>" if st else ""))
    a_.append(part("Test by hand", table(["Test", "Steps", "Expected", "Why by hand"],
              [[E(h["id"]) + (f"<br>{E(h['device'])}" if h.get("device") else ""), E(h.get("steps", "")), E(h.get("expected", "")), E(h.get("why", ""))]
               for h in hts]) if hts else "<p>Nothing to test by hand: look at the screens and videos.</p>"))
    a_.append(part("Not checked", table(["What", "Who does it", "Why"], [[E(w), E(who), E(why) or "Not said"] for w, who, why in gaps]) if gaps else ""))
    qs = [x for x in qa.get("questions") or [] if mine(x)]
    a_.append(part("Open questions", table(["Question", "For", "Answer"],
              [[E(x.get("q", "")), E(f"{x.get('owner', '')} ({audience(x) or '?'})"), E(x.get("answer") or "Open")] for x in qs]) if qs else ""))
    dep = [d for d in qa.get("dependencies") or [] if not ticket or d.get("for", ticket) == ticket]
    a_.append(part("Depends on", table(["Ticket", "Status", "Note"], [[E(d.get("ticket", "")), E(d.get("status", "")), E(d.get("note", ""))] for d in dep]) if dep else ""))

    # ---- changes
    ch = [c for c in qa.get("changes") or [] if mine(c)]
    c_ = [part("Cause and fix", table(["Where", "Why it happened", "What the code does now"],
          [[E(x.get("area", "")) + (f"<br>{E(x.get('ticket') or ', '.join(x.get('tickets') or []))}" if len(ts) > 1 else ""),
            E(str(x.get("root_cause") or "Not stated")), E(str(x.get("fix") or "Not stated"))] for x in ch]) if ch else "")]
    rows = []
    for t in ts:
        fixed = t.get("fixed") or []
        rows += [[E(t["id"]), chip_("Done", "success"), E(f)] for f in ([fixed] if isinstance(fixed, str) else fixed)]
        rows += [[E(t["id"]), chip_("Not in this change", "warning"), E(n.get("item", "") + (f", in {n['ticket']}" if n.get("ticket") else f": {n.get('why', '')}"))]
                 for n in t.get("not_fixed") or []]
    c_.append(part("Scope", table(["Ticket", "Status", "Item"], rows) if rows else ""))
    crow = [[E(t["id"]), E(level_label(t["level"])) if t.get("level") else "Not set", "<br>".join(E(x) for x in checklist_lines(qa, t)) or "None"]
            for t in ts if t.get("level") or t.get("checklist")]
    c_.append(part("Check level and checklist", table(["Ticket", "Level", "Checklist"], crow) if crow else ""))

    differ = [[E(x) for x in (r if len(ts) > 1 else r[1:])] for r in design_state(qa, ts)[0]]
    heads = (["Ticket"] if len(ts) > 1 else []) + ["Screen", "Design", "App", "Why"]
    tabs = [("Overview", "".join(o)), ("Screens", (screens_tab(qa, cases, ts) if cases else "") + long("Different from the design", heads, differ)), ("Tests", tests_tab(qa, mine)),
            ("Risks", "".join(r_)), ("For QA", "".join(a_)), ("Changes", "".join(c_))]
    KIT = _kit_url()
    state = f"{passed} of {len(cases)} cases pass" if cases else "Machine proof only"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
<link rel="stylesheet" href="{KIT}/kit.css"><script src="{KIT}/kit.js" defer></script>
<style>{CSS}</style>
</head><body><x-page width="wide" heading="{E(title)}" description="{E(lead)}">
<x-chip slot="title-end" tone="{'success' if good else 'danger'}" variant="solid">{E(state)}</x-chip>
<x-tabs accessibilityLabel="Part of the report">{''.join(f'<x-tab heading="{h}"><x-stack gap="lg">{x}</x-stack></x-tab>' for h, x in tabs if x)}</x-tabs>
</x-page></body></html>
"""


# ---------------------------------------------------------------- comment
def mention(m):
    uid, name = m.split(":", 1)
    return f'<mention class="mention" data-id="{uid}" data-type="user" data-text="@{name}">@{name}</mention>'


def needs_report(qa):
    """A page only when the comment would get long; a small fix is a comment with inline players."""
    q = qa.get("qa", {})
    return (len(qa.get("cases", [])) > 5 or len(q.get("hand_tests", [])) > 1 or bool(qa.get("reviews"))
            or bool(qa.get("release_blockers")) or len(qa.get("bugs_found", [])) > 2 or len(qa.get("tickets", [])) > 1)


def setup_of(q, mine):
    """Setup items are strings (every ticket) or {"text", "ticket"} (one ticket of a batch)."""
    return [x if isinstance(x, str) else x.get("text", "") for x in q.get("setup", [])
            if isinstance(x, str) or mine(x)]


def proof_line(qa, mine):
    """One line: every technique by its full name with its numbers. The report page has the rest."""
    bits = []
    red, listed = repro_state(qa, mine)
    if listed:
        bits.append(f"{listed} repro test{'s' if listed != 1 else ''}" + (" red before the fix, green after" if red == listed else ""))
    killed, total, _ = mutants(qa)
    for n, e in by_technique(qa, mine).items():
        if n == "mutation" and total:
            continue  # said below, with how many were killed
        name, _, unit = tech(n)
        name = name[0].lower() + name[1:]
        bits.append(name + (f" ({e['runs']:,} {unit})" if e["runs"] > 1 else ""))
    if total:
        bits.append(f"mutation test ({killed} of {total} mutants killed)")
    if (qa.get("proof") or {}).get("suites"):
        bits.append(f"suite {qa['proof']['suites']}")
    return ", ".join(bits)


def qa_text(c):
    """What a case row says to QA: `qa_text` (plain words, no tool or protocol names) when the case has one,
    else `shows`. `shows` may stay technical for the report page and the clip caption."""
    return c.get("qa_text") or c.get("shows", "")


def cut(x):
    """Text for a markdown cell: one line, no pipe."""
    return re.sub(r"\s*\n\s*", " ", str(x or "").strip()).replace("|", "\\|")


def md_table(heads, rows):
    return ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)] + ["| " + " | ".join(cut(c) for c in r) + " |" for r in rows]


def evidence_cell(qa, c):
    """The links of one case: screenshots, videos, the bug before the fix, close-ups. Never an empty cell."""
    out = []
    g = grid_record(qa, c)
    if g:
        url = qa.get("links", {}).get(f"{c['id']}-grid")
        out.append(f'▶ <a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">{num(g.get("shots"))} screenshots</a>'
                   if url else grid_cell(qa, c))
    for p in plats(qa):
        v, why = cell(qa, c, p)
        if v and v.startswith(("http", "/api/")):
            out.append(clip_cell(f"{PLAT.get(p, p)} video", v))
        elif v:
            out.append(os.path.basename(v))
        elif p not in (g.get("platforms") or []) and (why or not g):
            out.append(f"no {PLAT.get(p, p)}: {why}" if why else f"no {PLAT.get(p, p)} picture")
    bf = before_src(qa, c)
    if bf:
        out.append(clip_cell("before the fix", bf) if bf.startswith(("http", "/api/")) else f"before: {os.path.basename(bf)}")
    for i, st in enumerate(c.get("stills", [])):
        src, cap = still_src(qa, c, i, st), "close-up: " + st.get("caption", "")
        out.append(f'▶ <a href="{html.escape(src, quote=True)}" target="_blank" rel="noopener">{html.escape(cap)}</a>'
                   if src.startswith(("http", "/api/")) else f"{cap} ({os.path.basename(src)})")
    if not g and str(c.get("result", "")).lower().startswith("blocked"):
        return "Not shot, see the result"
    return " · ".join(out) or "In the report"


CORE = ("repro", "edge", "qa", "task", "feature")


def comment(qa, ticket=None, status=None, mentions=()):
    """What a reader without context gets on the ticket, in the order they ask: who wanted what, what was wrong and
    what is there now, what QA does, the evidence, the risks, cause and fix. Tables, one line per row. With a report
    page, regression and smoke cases and everything for developers stay there."""
    ts, cases, mine = tickets_of(qa, ticket), cases_of(qa, ticket), for_ticket(ticket)
    b, q = qa.get("build", {}), qa.get("qa", {})
    report = qa.get("report_url")
    status = status or gate_status(qa, [t["id"] for t in ts])
    one = ts[0] if len(ts) == 1 else None
    hts = [h for h in q.get("hand_tests", []) if mine(h)]
    say = lambda v: ", ".join(v) if isinstance(v, list) else str(v or "")
    L = [(" ".join(mention(m) for m in mentions) + " " if mentions else "") + f"**{status}.** "
         + ((one.get("summary") or f"Fixed: {'; '.join(one['fixed']) if isinstance(one.get('fixed'), list) else say(one.get('fixed'))}.") if one
            else qa.get("headline", ""))]
    for t in ts:
        if t.get("story"):
            L += ["", ("" if one else f"**{t['id']}** ") + f"_{t['story'].strip()}_"]
    rows = [([] if one else [t["id"]]) + [w, x, y] for t in ts for w, x, y in user_rows(t, qa)]
    if rows:
        lead = [] if one else ["Ticket"]
        if any(r[-2] for r in rows):
            L += [""] + md_table(lead + ["What the user sees", "Before", "After"], [r[:-2] + [r[-2] or "Not described", r[-1]] for r in rows])
        else:
            L += [""] + md_table(lead + ["Where", "What the user sees now"], [r[:-2] + r[-1:] for r in rows])

    differ = design_state(qa, ts)[0]
    if differ:
        L += [""] + md_table(([] if one else ["Ticket"]) + ["Different from the design", "Design", "App", "Why"], [r[1:] if one else r for r in differ])

    # ---- what QA does
    shown = [c for c in cases if str(c.get("kind", "")).lower() != "machine"]
    machine = [c for c in cases if str(c.get("kind", "")).lower() == "machine"]
    grids = any(c.get("grid") for c in shown)
    videos = any(cell(qa, c, p)[0] for c in shown for p in plats(qa))
    look = ("Look at the screenshots and videos" if grids and videos else "Look at the screenshots" if grids else "Watch the videos")
    ids = ", ".join(h["id"] for h in hts)
    f = [("Build", b.get("qa_build") or build_text(b)),
         ("What to do", f"{look}, then test {ids} by hand" if hts else f"{look}. Nothing to test by hand"),
         ("Before you start", "; ".join(setup_of(q, mine)))]
    if one:
        f += [("Other apps", say(one.get("other_apps"))), ("Side effects", say(one.get("side_effects")))]
    gaps = not_checked(qa, mine)
    f.append(("Not checked", "; ".join(f"{w} ({who} does it" + (f": {why}" if why else "") + ")" for w, who, why in gaps)))
    qs = [x for x in qa.get("questions", []) if mine(x) and audience(x) == "qa" and not x.get("answer")]
    f.append(("Question for you", "; ".join(x.get("q", "") for x in qs)))
    for t in ts:
        tag = "" if one else f" {t['id']}"
        figma = str(t.get("figma", ""))
        f.append((f"Design{tag}", f'<a href="{html.escape(figma, quote=True)}" target="_blank" rel="noopener">Figma</a>'
                  if figma.startswith("http") else ""))
        lines = checklist_lines(qa, t, short=bool(report))
        f.append((f"Check level{tag}", ". ".join(x for x in [level_label(t["level"]) if t.get("level") else "", "; ".join(lines)] if x)))
    L += [""] + md_table(["For QA", "Details"], [[k, v] for k, v in f if v.strip()])
    if hts:
        L += [""] + md_table(["By hand", "Steps", "Expected"],
                             [[h["id"] + (f", {h['device']}" if h.get("device") else ""), h["steps"], h["expected"]] for h in hts])

    # ---- evidence
    core = [c for c in shown if str(c.get("kind", "")).lower() in CORE] if report else shown
    core = core or shown
    if core:
        L += [""] + md_table(["Case", "What was tried", "Result", "Evidence"],
                             [[c["id"], qa_text(c) + (f" (note: {c['watch_note']})" if c.get("watch_note") else ""), c.get("result", ""),
                               evidence_cell(qa, c)] for c in core])
    more = [c for c in cases if c not in core]
    if more and report:
        ok = sum(1 for c in more if str(c.get("result", "")).lower().startswith("pass"))
        L += ["", f"{len(more)} more case{'s' if len(more) != 1 else ''} (regression, smoke, automated): {ok} passed, in the report."]
    elif machine:
        L += ["", "Checked by automated tests: " + "; ".join(f"{qa_text(c)} ({c.get('result', '')})" for c in machine) + "."]

    # ---- risks
    risks = by_severity([r for r in qa.get("risks", []) if mine(r)])
    if risks:
        L += [""] + md_table(["Risk", "Level", "If it happens", "What limits it"],
                             [[r.get("risk"), str(r.get("severity") or "not rated").capitalize(), r.get("what") or "Not described",
                               r.get("mitigation") or "Nothing yet"] for r in risks])
    else:
        L += ["", "**Risks:** none found." if "risks" in qa else "**Risks:** not assessed."]
    side = [x for x in qa.get("side_defects", []) if not ticket or x.get("for", ticket) == ticket]
    if side:
        L += ["", "**Also found:** " + "; ".join(
            f"{x.get('what')} ({x.get('ticket') or ('fixed in ' + str(x['fixed_in']) if x.get('fixed_in') else 'no ticket yet')}"
            + (", was there before this change" if x.get("pre_existing") else "") + ")" for x in side) + "."]

    # ---- for who wants to know why
    end = lambda x: str(x).strip().rstrip(".") + "."
    ch = [c for c in qa.get("changes", []) if mine(c)]
    if one and ch:
        L += ["", "**Cause:** " + " ".join(end(c["root_cause"]) for c in ch if c.get("root_cause"))
              , "", "**Fix:** " + " ".join(end(c["fix"]) for c in ch if c.get("fix"))
              + (f" [Merge request]({one['mr']})" if str(one.get("mr", "")).startswith("http") else "")]
    if not report:  # no page to hold the rest
        rest = [f"not in this change: {n.get('item')} ({n.get('ticket') or n.get('why', '')})" for t in ts for n in t.get("not_fixed", [])]
        rest += [f"depends on {d.get('ticket')} ({d.get('status')})" for d in qa.get("dependencies", []) if not ticket or d.get("for", ticket) == ticket]
        rest += [f"question for {x.get('owner')}: {x.get('q')}" for x in qa.get("questions", []) if mine(x) and audience(x) != "qa" and not x.get("answer")]
        rest += [f"before release: {r.get('item')} ({r.get('why')})" for r in qa.get("release_blockers", []) if mine(r)]
        if rest:
            L += ["", "**For the team:** " + "; ".join(rest) + "."]
    line = proof_line(qa, mine)
    if line or report:
        L += ["", "**Proof:** " + (line + "." if line else "") + (f' <a href="{html.escape(report, quote=True)}" target="_blank" rel="noopener">Full report</a>' if report else "")]
    return "\n".join(L) + "\n"


# Words that say nothing, and code in a text for people who do not read code.
EMPTY_WORDS = re.compile(r"\b(seamless(ly)?|robust(ly|ness)?|leverag\w+|utili[sz]e[sd]?|delve|elevat\w+|empower\w*|comprehensive(ly)?|"
                         r"ensur(e|es|ing)|enhanc\w+|streamlin\w+|crucial|pivotal|in order to|it is important to note|successfully)\b", re.I)
CODE_WORDS = re.compile(r"\b[a-z]+[A-Z][A-Za-z]*\b(?<!iPhone)(?<!iPad)(?<!iOS)|\b[a-z]+_[a-z_]+\b|\b\w+\.(tsx?|jsx?|py|kt|swift)\b|\(\)|\b(null|undefined|payload|endpoint|"
                        r"boolean|regression suite|race condition|re-?render\w*)\b")


def rewrite(text, limit=45):
    """What to rewrite before posting: too long to read without scrolling, empty words, code words, empty cells."""
    out = []
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) > limit:
        out.append(f"{len(lines)} lines, at most {limit}: move cases or details to the report")
    for l in lines:
        plain = re.sub(r"<[^>]+>|\]\([^)]*\)|https?://\S+", " ", l)
        # The check level cell is a list: judge each answer, not their sum.
        for i, c in enumerate(re.split(r"[|;]" if l.startswith("| Check level") else r"\|", plain.strip("| "))):
            c = c.strip()
            if len(c.split()) > 40:
                out.append(f"{len(c.split())} words in one cell or line, at most 40: \"{c[:70]}...\"")
            if l.startswith("|") and i and c in ("—", "-", "–", "Not checked"):
                out.append(f"a cell says only \"{c}\": give the reason, or who does it")
        if l.startswith(("**Cause:**", "**Fix:**", "**Proof:**")):
            continue
        for rx, why in ((EMPTY_WORDS, "says nothing"), (CODE_WORDS, "is a code word"), (re.compile("—"), "em dash")):
            m = rx.search(plain)
            if m:
                out.append(f"\"{m.group(0)}\" {why}: \"{plain.strip()[:80]}\"")
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- merge request
def proof_head(qa):
    """The header `verdict.py prove` wrote (sha, exit, toolchain, ...) and its repro lines, or ({}, {})."""
    p = (qa.get("proof") or {}).get("log", "proof.log")
    p = p if os.path.isabs(p) else os.path.join(os.path.dirname(qa["_path"]), p)
    head, repro = {}, {}
    try:
        for line in open(p, errors="ignore"):
            if line.startswith("----"):
                break
            if line.startswith("repro\t"):
                _, base, at_head, cmd = line.rstrip("\n").split("\t", 3)
                repro[cmd] = (base, at_head)
            elif "=" in line:
                k, v = line.rstrip("\n").split("=", 1)
                head.setdefault(k, v)
    except OSError:
        pass
    return head, repro


def rollout_lines(qa):
    """Where the change goes: `rollout` {"target": branch, "plan": "through int, then production", "notes": []}."""
    r = qa.get("rollout") or {}
    L = [f"Target branch: {r['target']}"] if r.get("target") else []
    L += [f"Plan: {r['plan']}"] if r.get("plan") else []
    return L + [str(x) for x in r.get("notes") or []]


def md(x):
    """Text inside a markdown table cell."""
    return re.sub(r"\s*\n\s*", " ", str(x or "—")).replace("|", "\\|")


def mr(qa, ticket=None):
    """The description a reviewer reads, in four parts: what changed and why, how it was tested, risks, and
    the report with the rollout. Missing parts are printed as missing, so nobody has to ask whether they were
    looked at. The reader knows the code, so commands and commits stay."""
    ts, cases, mine = tickets_of(qa, ticket), cases_of(qa, ticket), for_ticket(ticket)
    b, pr = qa.get("build", {}), qa.get("proof", {})
    if ticket:  # the run's smoke covers every ticket of the batch
        cases = cases + [c for c in qa.get("cases", []) if c.get("kind") == "Smoke" and c not in cases]
    L = [t["summary"] if len(ts) == 1 else f"- **{t['id']}**: {t['summary']}" for t in ts if t.get("summary")]
    L = L or [qa.get("headline", "")]

    L += ["", "## 1. What changed"]
    changes = [c for c in qa.get("changes", []) if mine(c)]
    for c in changes:
        tag = c.get("ticket") or ", ".join(c.get("tickets") or [])
        L += ["", f"### {c.get('area', '')}" + (f" ({tag})" if tag and not ticket else ""), "",
              f"- **Root cause:** {c.get('root_cause') or 'not stated'}", f"- **Fix:** {c.get('fix') or 'not stated'}",
              f"- **What a user notices:** {c.get('behavior_change') or 'not stated'}"]
    if not changes:
        L += ["", "Not stated."]

    head, ran = proof_head(qa)
    sha = str(b.get("commit", ""))
    L += ["", "## 2. How it was tested", "", f"- **Commit tested:** {sha[:10] or 'not stated'}"
          + (f", with {', '.join(b['contains'])}" if len(b.get("contains") or []) > 1 else "")]
    if pr.get("command"):
        exit_ = f"exit {head['exit']}" if head.get("exit") else "no recorded run"
        L += [f"- **Command** ({exit_}, in a clean worktree of the commit):", "", "  ```sh", f"  {pr['command']}", "  ```", ""]
    L += [f"- **Result:** {pr['suites']}"] if pr.get("suites") else []
    tools = ", ".join(x for x in [head.get("toolchain", ""), ", ".join(f"{k} {v}" for k, v in (b.get("toolchain") or {}).items())] if x)
    L.append(f"- **Toolchain:** {tools or 'not stated'}")
    for r in [r for r in pr.get("repro", []) if mine(r)]:
        got = ran.get(r.get("command"))
        L.append(f"- **Repro test:** {r.get('test', '')}: " + (f"base {got[0]}, fix {got[1]}" if got else "no recorded run"))
    none = pr.get("repro_none") or {}
    L += [f"- **No repro test for {t['id']}:** {none[t['id']]}" for t in ts if none.get(t["id"])]
    for x in [x for x in pr.get("techniques", []) if mine(x)]:
        L.append(f"- **{str(x.get('name', '')).capitalize()} test:** {x.get('target', '')}"
                 + (f", {x['runs']} runs" if x.get("runs") else "") + f": {x.get('result', '')}")
    L += [f"- **Skipped tests in `{f}`:** {why}" for f, why in (pr.get("skipped_tests") or {}).items()]
    L.append(f"- **Tried on:** {build_text(b)}, {b.get('bundle', '')}")
    if cases:
        L += ["", "| Case | What it shows | Result | Evidence |", "|---|---|---|---|"]
    links = qa.get("links", {})
    for c in cases:
        ev = [f"[{n}]({links[k]})" for n, k in [("before", f"{c['id']}-before"), ("screenshots", f"{c['id']}-grid")]
              + [(f"{PLAT.get(p, p)} video", f"{c['id']}-{p}") for p in plats(qa)] if links.get(k)]
        covered = set(grid_record(qa, c).get("platforms") or [])
        for p in plats(qa) if str(c.get("kind", "")).lower() != "machine" else []:
            v, why = cell(qa, c, p)
            if not v and p not in covered:
                ev.append(f"not shown on {PLAT.get(p, p)}" + (f": {why}" if why else ""))
        ev += [c["covered_by"]] if c.get("covered_by") else []
        L.append(f"| {c['id']} | {md(c.get('shows'))} | {md(c.get('result'))} | {md('; '.join(ev))} |")

    L += ["", "## 3. Risks", ""]
    risks = [r for r in qa.get("risks", []) if mine(r)]
    if risks:
        L += ["| Risk | Severity | What happens | Mitigation | Evidence |", "|---|---|---|---|---|"]
        L += ["| " + " | ".join(md(r.get(k)) for k in ("risk", "severity", "what", "mitigation", "evidence")) + " |" for r in risks]
    else:
        L.append("None found." if "risks" in qa else "Not stated.")
    reg = [r for r in qa.get("regression", []) if mine(r)]
    if reg:
        L += ["", "Shared code this touches:", ""] + [f"- {r.get('code', '')}: {r.get('effect', '')}" for r in reg]
    for t in ts:
        L += [f"- Not in this change: {n.get('item')}" + (f" ({n.get('ticket') or n.get('why')})") for n in t.get("not_fixed", [])]

    L += ["", "## 4. Report and rollout", "",
          f"- **Report:** {qa['report_url']}" if qa.get("report_url") else "- **Report:** not published"]
    L += [f"- {x}" for x in rollout_lines(qa)] or ["- Rollout: not stated"]
    L += [f"- **Ships as:** {b['ships']}"] if b.get("ships") else []
    L += [f"- **Before release:** {r.get('item')}: {r.get('why')}" for r in qa.get("release_blockers", []) if mine(r)]
    return "\n".join(L) + "\n"


def hints(text, name="the comment"):
    for h in rewrite(text):
        print(f"rewrite {name}: {h}", file=sys.stderr)


def write_comments(qa, d, status, mentions):
    """comment.md, or one comment-<ticket>.md per ticket: each reader sees only their ticket."""
    ids = [t["id"] for t in qa.get("tickets", [])]
    out = []
    for t in ids if len(ids) > 1 else [None]:
        p = os.path.join(d, f"comment-{t}.md" if t else "comment.md")
        text = comment(qa, t, status, mentions)
        open(p, "w").write(text)
        hints(text, os.path.basename(p))
        out.append(p)
    return ", ".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("html"); s.add_argument("qa"); s.add_argument("--ticket"); s.add_argument("--out")
    s = sub.add_parser("comment"); s.add_argument("qa"); s.add_argument("--ticket"); s.add_argument("--status", help="default: what the gate's last ready record says")
    s.add_argument("--mention", action="append", default=[], help="<user id>:<Name>, e.g. the QA who reported it")
    s.add_argument("--out")
    s = sub.add_parser("mr"); s.add_argument("qa"); s.add_argument("--ticket"); s.add_argument("--out")
    s = sub.add_parser("links"); s.add_argument("qa"); s.add_argument("--set", action="append", default=[])
    s = sub.add_parser("publish"); s.add_argument("qa"); s.add_argument("--slug", required=True)
    s.add_argument("--visibility", default="domain"); s.add_argument("--status", help="default: what the gate's last ready record says")
    s.add_argument("--report", choices=["auto", "yes", "no"], default="auto")
    s.add_argument("--attach", help="ticket ref: clips become attachments of the ticket, played inline in the comment or, with \"comment_clips\": \"link\" in config.json, linked to open in a new tab")
    s.add_argument("--mention", action="append", default=[], help="<user id>:<Name>")
    a = ap.parse_args()
    qa = load(a.qa)
    if a.cmd == "publish":
        import subprocess
        pub = os.path.expanduser(os.environ.get("WRECKIT_PUBLISH", "~/.config/wreck-it/publish.sh"))
        if not os.path.exists(pub):
            sys.exit(f"no publisher at {pub}: a script `<file> <slug> <visibility>` that prints the file's link")
        raw = json.load(open(a.qa))
        links = raw.setdefault("links", {})
        shas = raw.setdefault("link_sha256", {})
        d = os.path.dirname(qa["_path"])
        def upload(key, v):
            if not v or NOT_FILMED.match(v) or v.startswith(("http", "/api/")):
                return
            f = v if os.path.isabs(v) else os.path.join(d, v)
            if not os.path.isfile(f):
                sys.exit(f"{key}: no file at {f}")
            sha = hashlib.sha256(open(f, "rb").read()).hexdigest()
            if links.get(key) and shas.get(key, sha) == sha:
                return  # this file is up already (or uploaded before fingerprints were kept): a rerun must not
                # attach it again; a refilmed one, whose fingerprint differs, goes up again
            if a.attach:
                att = os.path.expanduser(os.environ.get("WRECKIT_ATTACH", "~/.config/wreck-it/attach.sh"))
                url = subprocess.check_output([att, a.attach, f], text=True).strip().splitlines()[-1]
            else:
                # The publisher keys a file by its name, and every run has a "SMOKE-01-ios.mp4": upload a
                # copy named after this run, or it lands as a new version of another run's clip.
                import shutil, tempfile
                tmp = os.path.join(tempfile.mkdtemp(), f"{a.slug}-{os.path.basename(f)}".lower())
                shutil.copyfile(f, tmp)
                try:
                    url = subprocess.check_output([pub, tmp, f"{a.slug}-{key}".lower(), a.visibility], text=True).strip().splitlines()[-1]
                finally:
                    shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
            links[key] = url
            shas[key] = sha
            json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)  # saved per file: a failure midway keeps what is up
            print(f"{key}: {url}")

        def upload_grid(c):
            """A grid page is a web page: it goes to the publisher, never attached (a tracker downloads an
            attached .html instead of showing it)."""
            g = grid_record(qa, c)
            if not g:
                return
            key, f = f"{c['id']}-grid", g["_page"]
            if not g.get("page") or not os.path.isfile(f):
                sys.exit(f"{c['id']}: grid page {f} is missing: `grid.py compose` again")
            sha = hashlib.sha256(open(f, "rb").read()).hexdigest()
            if links.get(key) and shas.get(key) == sha:
                return
            links[key] = subprocess.check_output([pub, f, f"{a.slug}-{key}".lower(), a.visibility], text=True).strip().splitlines()[-1]
            shas[key] = sha
            json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)
            print(f"{key}: {links[key]}")

        for c in raw.get("cases", []):
            upload_grid(c)
            for p in plats(qa):
                upload(f"{c['id']}-{p}", c.get(p, ""))
            upload(f"{c['id']}-before", c.get("before", ""))
            for i, st in enumerate(c.get("stills", [])):
                upload(still_key(c, i), st.get("src", ""))
        json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)
        qa = load(a.qa)
        # The publisher keys a file by its name: a run's own name, or every run's
        # "report.html" lands as a new version of whichever run uploaded first.
        out = os.path.join(d, f"{a.slug}-report.html".lower())
        if a.report == "no" or (a.report == "auto" and not needs_report(qa)):
            print(f"no report page (small change); comment: {write_comments(qa, d, a.status, a.mention)}")
            return
        open(out, "w").write(page(qa))
        raw["report_url"] = subprocess.check_output([pub, out, f"{a.slug}-qa-report".lower(), a.visibility], text=True).strip().splitlines()[-1]
        json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)
        qa = load(a.qa)
        open(out, "w").write(page(qa))
        print(f"report: {raw['report_url']}\ncomment: {write_comments(qa, d, a.status, a.mention)}")
        return
    if a.cmd == "links":
        raw = json.load(open(a.qa))
        raw.setdefault("links", {}).update(dict(x.split("=", 1) for x in a.set))
        json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)
        return
    if a.ticket and not tickets_of(qa, a.ticket):
        sys.exit(f"no ticket {a.ticket} in {a.qa}")
    text = (page(qa, a.ticket) if a.cmd == "html" else mr(qa, a.ticket) if a.cmd == "mr"
            else comment(qa, a.ticket, a.status, a.mention))
    if a.cmd == "comment":
        hints(text)
    name = {"html": "report", "mr": "mr"}.get(a.cmd, "comment")
    out = a.out or os.path.join(os.path.dirname(qa["_path"]), name + (f"-{a.ticket}" if a.ticket else "")
                                + (".html" if a.cmd == "html" else ".md"))
    open(out, "w").write(text)
    print(out)


if __name__ == "__main__":
    main()
