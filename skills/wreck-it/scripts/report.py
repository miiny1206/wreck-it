#!/usr/bin/env python3
"""Render what QA reads from qa.json: a report page (html-kit v2) and the ticket comment.

  report.py html    <qa.json> [--out report.html]     the QA report; every case row links its grid and clips
  report.py comment <qa.json> [--ticket APP-1] [--status "Ready for Test"] [--out comment.md]
  report.py mr      <qa.json> [--ticket APP-1] [--out mr.md]   the merge request description: what changed and why,
                                                     how it was tested, risks, report link and rollout
  report.py links   <qa.json> --set <CASE>-<platform>=<url> ...   store uploaded clip links in qa.json
  report.py publish <qa.json> --slug <prefix> [--visibility domain]
        uploads every grid page, clip and still, then the report, through $WRECKIT_PUBLISH (default ~/.config/wreck-it/publish.sh:
        `publish.sh <file> <slug> <visibility>` prints the link), stores the links, writes comment.md

A clip cell shows its link once `links` has it, else the file name. "not filmed: <why>" is printed as
"not filmed" with the reason in the row's note, so QA sees at a glance which
platform has a video and why the other one does not.
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys

NOT_FILMED = re.compile(r"^not filmed\s*[:(—-]\s*(.*?)\)?$", re.I)
E = html.escape




def before_src(qa, c):
    return qa.get("links", {}).get(f"{c['id']}-before") or c.get("before", "")


def before_text(qa, c):
    """The bug on base, shot while reproducing it: a link next to the after, never a case of its own."""
    b = before_src(qa, c)
    if not b:
        return ""
    return f" **Before the fix:** [{c['id']} on base]({b})" if b.startswith(("http", "/api/")) \
        else f" **Before the fix:** {os.path.basename(b)} (not uploaded)"

def ref_text(b):
    """build.ref for people: a string as it is, a per-platform object as "ios <id>, android <id>"."""
    r = b.get("ref", "")
    return ", ".join(f"{k} {v}" for k, v in r.items()) if isinstance(r, dict) else str(r or "")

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


def checklist_lines(t):
    """Each checklist answer in screen words: '<item>: ✅ (C2)' or '<item>: N/A (why)'."""
    items = _levels().get("items", {})
    out = []
    for k, v in (t.get("checklist") or {}).items():
        v = str(v).strip()
        label = items.get(k, k)
        m = re.match(r"(?i)^n/?a\s*[:(—-]\s*(.*?)\)?$", v)
        if m:
            out.append(f"{label}: N/A ({m.group(1)})")
        else:
            rest = re.sub(r"(?i)^pass\s*[:—-]?\s*", "", v)
            out.append(f"{label}: ✅" + (f" ({rest})" if rest else ""))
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


# ---------------------------------------------------------------- html
def table(headers, rows):
    prim = ' listSlot="primary"'
    h = "".join(f'<x-table-header{prim if i == 0 else ""}>{E(x)}</x-table-header>' for i, x in enumerate(headers))
    body = "".join("<x-table-row>" + "".join(f"<x-table-cell>{c}</x-table-cell>" for c in r) + "</x-table-row>"
                   for r in rows)
    return f"<x-table><x-table-header-row>{h}</x-table-header-row><x-table-body>{body}</x-table-body></x-table>"


def chip(result):
    r = str(result).lower()
    tone = "success" if r == "pass" else "warning" if r.startswith("pass") else "danger"
    return f'<x-chip tone="{tone}">{E(result)}</x-chip>'


def page(qa, ticket=None):
    ts = tickets_of(qa, ticket)
    cases = cases_of(qa, ticket)
    b = qa.get("build", {})
    pr = qa.get("proof", {})
    mine = for_ticket(ticket)
    title = " + ".join(t["id"] for t in ts) + ": " + (ts[0].get("title", "") if len(ts) == 1 else "QA report")
    filmed, passed = counts(qa, cases)
    s = [f'<x-section heading="Summary"><p>{E(qa.get("headline", ""))}</p>',
         '<x-kpi-group>',
         f'<x-kpi heading="Cases passing" value="{passed}/{len(cases)}"></x-kpi>',
         f'<x-kpi heading="Videos ({" + ".join(PLAT.get(p, p) for p in plats(qa))})" value="{filmed}"></x-kpi>']
    ngrid = sum(1 for c in cases if c.get("grid"))
    if ngrid:
        s.append(f'<x-kpi heading="Screenshot grids" value="{ngrid}"></x-kpi>')
    if pr.get("suites"):
        s.append(f'<x-kpi heading="Unit tests" value="{E(str(pr["suites"]))}"></x-kpi>')
    mu = pr.get("mutation")
    if mu and mu.get("score") is not None:
        s.append(f'<x-kpi heading="Mutation score ({E(str(mu.get("total", "?")))} mutants)" value="{mu["score"]}%"></x-kpi>')
    bf = qa.get("bugs_found", [])
    if bf:
        fixed = sum(1 for x in bf if str(x.get("status", "")).lower().startswith("fixed"))
        s.append(f'<x-kpi heading="Bugs found ({fixed} fixed)" value="{len(bf)}"></x-kpi>')
    s.append("</x-kpi-group>")
    if qa.get("video_note"):
        s.append(f"<p>{E(qa['video_note'])}</p>")
    s.append("</x-section>")

    # scope
    rows = []
    for t in ts:
        for f in t.get("fixed", []):
            rows.append([E(t["id"]), "Fixed", E(f)])
        for n in t.get("not_fixed", []):
            rows.append([E(t["id"]), "Not in this change", E(n.get("item", "")) + (f" → {E(n['ticket'])}" if n.get("ticket") else f" ({E(n.get('why', ''))})")])
    s.append(f'<x-section heading="Scope">{table(["Ticket", "Status", "Item"], rows)}</x-section>')
    crow = [[E(t["id"]), E(level_label(t["level"])) if t.get("level") else "—",
             "<br>".join(E(x) for x in checklist_lines(t)) or "—"] for t in ts if t.get("level") or t.get("checklist")]
    if crow:
        s.append(f'<x-section heading="Check level and checklist">{table(["Ticket", "Level", "Checklist"], crow)}</x-section>')

    if qa.get("changes"):
        s.append('<x-section heading="What changed and why">'
                 + table(["Area", "Root cause", "Fix", "What a user notices"],
                         [[E(str(x.get(k) or "—")) for k in ("area", "root_cause", "fix", "behavior_change")]
                          for x in qa["changes"] if mine(x)]) + "</x-section>")

    # cases
    rows = []
    for c in cases:
        cells = []
        notes = [c.get("note", "")] if c.get("note") else []
        g = grid_record(qa, c)
        gurl = qa.get("links", {}).get(f"{c['id']}-grid")
        for p in plats(qa):
            v, why = cell(qa, c, p)
            if v:
                cells.append(f'<x-link href="{E(v)}">{PLAT.get(p, p)}</x-link>' if v.startswith(("http", "/api/")) else E(os.path.basename(v)))
            elif g and p in (g.get("platforms") or []):
                cells.append("in the screenshots")
            else:
                cells.append("not filmed")
                if why:
                    notes.append(f"{PLAT.get(p, p)} not filmed: {why}")
        shows = f"{E(c.get('shows', ''))}<br><x-text color=\"muted\">Expected: {E(c.get('expected', ''))}</x-text>"
        if g:
            shows += (f'<br><x-link href="{E(gurl)}">{E(grid_label(g))}</x-link>' if gurl
                      else f"<br>{E(grid_label(g))} ({E(os.path.basename(g.get('_page', '')))})")
        bf = before_src(qa, c)
        if bf:
            shows += (f'<br><x-link href="{E(bf)}">Before the fix (base)</x-link>' if bf.startswith(("http", "/api/"))
                      else f"<br>Before the fix (base): {E(os.path.basename(bf))}")
        for i, st in enumerate(c.get("stills", [])):
            src = still_src(qa, c, i, st)
            cap = E(st.get("caption", "close-up"))
            notes_html = f'<x-link href="{E(src)}">Close-up: {cap}</x-link>' if src.startswith(("http", "/api/")) else f"Close-up: {cap} ({E(os.path.basename(src))})"
            shows += f"<br>{notes_html}"
        if notes:
            shows += "".join(f'<br><x-text color="muted">{E(n)}</x-text>' for n in notes)
        rows.append([E(c["id"]), shows, chip(c.get("result", ""))] + cells)
    s.append(f'<x-section heading="Cases" description="Each video: the app on the left, requests on the right, '
             f'the step and counters at the bottom, a result card at the end.">'
             f'{table(["Case", "What it shows", "Result"] + [PLAT.get(p, p) for p in plats(qa)], rows)}'
             f'<p>Build: {E(b.get("version", ""))}, {E(b.get("channel", ""))} {E(ref_text(b))}, '
             f'{E(b.get("bundle", ""))}, commit <code>{E(b.get("commit", "")[:10])}</code>.</p>')
    for n in b.get("notes", []):
        s.append(f"<p>{E(n)}</p>")
    if b.get("contains") or b.get("missing"):
        s.append(f"<p>In this build: {E(', '.join(b.get('contains', [])) or '—')}. Not in it: {E(', '.join(b.get('missing', [])) or '—')}.</p>")
    s.append("</x-section>")

    # QA
    q = qa.get("qa", {})
    hts = q.get("hand_tests", [])
    body = []
    if q.get("setup"):
        body.append("<p>Setup:</p><ul>" + "".join(f"<li>{E(x)}</li>" for x in setup_of(q, mine)) + "</ul>")
    if hts:
        for h in hts:
            body.append(f'<x-card heading="{E(h["id"])}: {E(h.get("device", ""))}"><p>{E(h["steps"])}</p>'
                        f'<p><strong>Expected:</strong> {E(h["expected"])}</p>'
                        f'<x-text color="muted">Why by hand: {E(h.get("why", ""))}</x-text></x-card>')
        head = f"QA watches the videos and tests {len(hts)} case{'s' if len(hts) > 1 else ''} by hand"
    else:
        head = "QA only watches the videos"
    if q.get("build_note"):
        body.append(f'<x-alert tone="warning" heading="Build for the hand tests">{E(q["build_note"])}</x-alert>')
    s.append(f'<x-section heading="{E(head)}">{"".join(body) or "<p>No hand test needed.</p>"}</x-section>')

    def sect(key, head, cols, f, intro=""):
        items = qa.get(key, [])
        if items or intro:
            s.append(f'<x-section heading="{head}">' + (f"<p>{E(intro)}</p>" if intro else "")
                     + (table(cols, [f(x) for x in items]) if items else "") + "</x-section>")

    sect("regression", "Regression", ["Shared code changed", "Effect elsewhere"],
         lambda x: [E(x.get("code", "")), E(x.get("effect", ""))], qa.get("regression_summary", ""))
    sect("release_blockers", "Before release (not QA items)", ["Item", "Why"],
         lambda x: [E(x.get("item", "")), E(x.get("why", ""))])
    sect("risks", "Risks", ["Risk", "Severity", "What happens", "Mitigation", "Evidence"],
         lambda x: [E(str(x.get(k) or "—")) for k in ("risk", "severity", "what", "mitigation", "evidence")])
    ro = rollout_lines(qa)
    if ro:
        s.append('<x-section heading="Rollout"><ul>' + "".join(f"<li>{E(x)}</li>" for x in ro) + "</ul></x-section>")

    # machine proof + bugs found
    rows = []
    for r in pr.get("repro", []):
        rows.append(["Repro", E(r.get("test", "")), "fails on base, passes on head"])
    for x in [x for x in pr.get("techniques", []) if mine(x)]:
        rows.append([E(x.get("name", "")), E(x.get("target", "")),
                     E(f"{x.get('runs', '')} runs, {x.get('result', '')}".strip(", ")) + (f": {E(x['found'])}" if x.get("found") else "")])
    if mu:
        rows.append(["mutation", E(", ".join(mu.get("files", []))[:200]),
                     E(f"{mu.get('killed', '?')}/{mu.get('total', '?')} killed ({mu.get('score', '?')}%), survivors: {mu.get('survivors_note', 'none')}")])
    intro = pr.get("summary") or ""
    s.append(f'<x-section heading="Machine tests" description="Run by the verifier at the build commit: {E(pr.get("command", ""))}">'
             + (f"<p>{E(intro)}</p>" if intro else "") + table(["Technique", "On", "Result"], rows))
    if qa.get("bugs_found"):
        s.append('<x-section heading="Bugs found on the way">' + table(["ID", "Bug", "Severity", "Status"],
                 [[E(x.get("id", "")), E(x.get("bug", "")), E(x.get("severity", "")), E(x.get("status", ""))] for x in qa["bugs_found"]]) + "</x-section>")
    s.append("</x-section>")

    sect("reviews", "Reviews", ["Reviewer", "Verdict", "Main points now"],
         lambda x: [E(x.get("reviewer", "")), E(x.get("verdict", "")), E(x.get("points", ""))],
         "Each reviewer read the ticket and the code from one point of view, without the author's summary."
         if qa.get("reviews") else "")
    sect("side_defects", "Side defects", ["What", "Ticket"], lambda x: [E(x.get("what", "")) + (" (pre-existing)" if x.get("pre_existing") else ""), E(x.get("ticket") or (f"fixed in {x['fixed_in']}" if x.get("fixed_in") else ""))])
    sect("dependencies", "Depends on", ["Ticket", "Status", "Note"],
         lambda x: [E(x.get("ticket", "")), E(x.get("status", "")), E(x.get("note", ""))])
    sect("questions", "Open questions", ["Question", "For", "Owner", "Answer"],
         lambda x: [E(x.get("q", "")), E(audience(x) or "?"), E(x.get("owner", "")), E(x.get("answer") or "open")])

    KIT = _kit_url()
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
<link rel="stylesheet" href="{KIT}/kit.css"><script src="{KIT}/kit.js" defer></script>
</head><body><x-page width="wide" heading="{E(title)}" description="QA report, build {E(b.get('version', ''))}, commit {E(b.get('commit', '')[:10])}">
<x-toc slot="aside"></x-toc>
{''.join(s)}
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


def proof_line(pr, mine):
    """One line: what the machine proved, by name. Details are on the report page."""
    bits = []
    reps = [x for x in pr.get("repro", []) if mine(x)]
    if reps:
        bits.append("repro test red on base, green on head" + (f" ({len(reps)})" if len(reps) > 1 else ""))
    runs = {}  # one entry per technique name, in order; run counts only where they mean something (> 1)
    for x in [x for x in pr.get("techniques", []) if mine(x)]:
        try:
            r = int(float(x.get("runs") or 0))
        except (TypeError, ValueError):
            r = 0
        runs.setdefault(str(x.get("name")), []).extend([str(r)] if r > 1 else [])
    bits += [n + (f" ({' + '.join(rs)} runs)" if rs else "") for n, rs in runs.items()]
    mu = pr.get("mutation")
    if mu and mu.get("score") is not None:
        bits.append(f"mutation {mu['score']}%")
    return "; ".join(bits)


def qa_text(c):
    """What a case row says to QA: `qa_text` (plain words, no tool or protocol names) when the case has one,
    else `shows`. `shows` may stay technical for the report page and the clip caption."""
    return c.get("qa_text") or c.get("shows", "")


def comment(qa, ticket=None, status="Ready for Test", mentions=()):
    """What QA reads on the ticket, written for a QA who does not read code: status and what changed for
    the user, the build to install, what QA has to do, setup, defects filed, one table (videos, stills and
    watch notes all inside it), hand tests, questions for QA. Cases that only a machine checks are one line
    under the table. Developer details (machine proof, report link) are one footer line; everything else
    (review findings, dependencies, signing, risks, not fixed) is on the report page."""
    ts = tickets_of(qa, ticket)
    cases = cases_of(qa, ticket)
    b = qa.get("build", {})
    q = qa.get("qa", {})
    mine = for_ticket(ticket)
    hts = [h for h in q.get("hand_tests", []) if mine(h)]
    one = ticket or len(ts) == 1
    summary = " ".join(t["summary"] for t in ts if t.get("summary"))  # one or two sentences for QA
    fixed = "; ".join(f for t in ts for f in t.get("fixed", []))
    L = [(" ".join(mention(m) for m in mentions) + " ") if mentions else ""]
    L[0] += f"**{status}.** " + (summary if summary and one else f"Fixed: {fixed}." if fixed and one
                                 else qa.get("headline", ""))
    L.append("")
    if one and ts and ts[0].get("level"):
        L += [f"**Check level:** {level_label(ts[0]['level'])}", ""]
    L.append(f"**Build to test:** {b['qa_build']}." if b.get("qa_build") else
             f"**Build to test:** {b.get('version', '')} ({b.get('channel', '')} {ref_text(b)}).")
    L.append("")
    ids = ", ".join(h["id"] for h in hts)
    shown_ = [c for c in cases if str(c.get("kind", "")).lower() != "machine"]
    grids = any(c.get("grid") for c in shown_)
    videos = any(cell(qa, c, p)[0] for c in shown_ for p in plats(qa))
    look = ("look at the screenshots and watch the videos" if grids and videos else
            "look at the screenshots" if grids else "watch the videos")
    L.append(f"**What QA does:** {look}, then test {ids} by hand (steps below)." if hts
             else f"**What QA does:** {look}. Nothing to test by hand.")
    setup = setup_of(q, mine)
    if setup:
        L += ["", "**Before you start:**"] + [f"- {x}" for x in setup]
    side = [x for x in qa.get("side_defects", []) if not ticket or x.get("for", ticket) == ticket]
    filed = [x for x in side if x.get("ticket")]
    fixed = [x for x in side if not x.get("ticket") and x.get("fixed_in")]
    if filed:
        L += ["", "**Found during testing, filed as its own ticket:**"] + [
            f"- {x.get('ticket')}" + (" (pre-existing, not caused by this change)" if x.get("pre_existing") else "")
            + f": {x.get('what')}" for x in filed]
    if fixed:
        L += ["", "**Found during testing, fixed in a commit of its own:**"] + [
            f"- {x.get('fixed_in')}" + (" (pre-existing, not caused by this change)" if x.get("pre_existing") else "")
            + f": {x.get('what')}" for x in fixed]
    shown = [c for c in cases if str(c.get("kind", "")).lower() != "machine"]
    machine = [c for c in cases if str(c.get("kind", "")).lower() == "machine"]
    P = plats(qa)
    if shown and grids:
        L += ["", "| # | What it shows | Result | Screenshots | Video |", "|---|---|---|---|---|"]
    elif shown:
        L += ["", "| # | What the video shows | Result | " + " | ".join(PLAT.get(p, p) for p in P) + " |",
              "|---|---|---|" + "---|" * len(P)]
    for c in shown if grids else []:
        vids = [clip_cell(f"{c['id']} {PLAT.get(p, p)}", v) if v.startswith(("/api/", "http")) else os.path.basename(v)
                for p in P for v in [cell(qa, c, p)[0]] if v]
        covered = set(grid_record(qa, c).get("platforms") or [])
        miss = [PLAT.get(p, p) + (f" ({why})" if why else "") for p in P for v, why in [cell(qa, c, p)]
                if not v and p not in covered]
        text = qa_text(c) + (f" **Note:** {c['watch_note']}" if c.get("watch_note") else "") + \
            (f" **Not shown on:** {'; '.join(miss)}" if miss else "") + before_text(qa, c)
        L.append(f"| {c['id']} | {text} | {c.get('result', '')} | {grid_cell(qa, c)} | {' · '.join(vids) or '—'} |")
        for i, st in enumerate(c.get("stills", [])):
            src = still_src(qa, c, i, st)
            img = f"![{c['id']} still]({src})" if src.startswith(("http", "/api/")) else f"{os.path.basename(src)} (not uploaded)"
            L.append(f"| {c['id']} | {st.get('caption', 'close-up')} |  | {img} |  |")
    for c in [] if grids else shown:
        cells = []
        for p in P:
            v, why = cell(qa, c, p)
            if v and (v.startswith("/api/") or v.startswith("http")):  # an attachment of this ticket, or a page
                cells.append(clip_cell(f"{c['id']} {PLAT.get(p, p)}", v))
            elif v:
                cells.append(os.path.basename(v))
            else:  # a short reason saves QA asking why; a long one is on the report page
                cells.append(f"no video ({why})" if why and len(why) <= 40 else "no video")
        text = qa_text(c) + (f" **Note:** {c['watch_note']}" if c.get("watch_note") else "") + before_text(qa, c)
        L.append(f"| {c['id']} | {text} | {c.get('result', '')} | " + " | ".join(cells) + " |")
        for i, st in enumerate(c.get("stills", [])):  # evidence too small in the video, a row of its own: never a big image
            col = st.get("platform") or next((p for p in P if cell(qa, c, p)[0]), P[0])
            src = still_src(qa, c, i, st)
            img = f"![{c['id']} still]({src})" if src.startswith(("http", "/api/")) else f"{os.path.basename(src)} (not uploaded)"
            L.append(f"| {c['id']} | {st.get('caption', 'close-up')} |  | "
                     + " | ".join(img if p == col else "" for p in P) + " |")
    if machine:
        if qa.get("report_url"):
            L += ["", f"{len(machine)} more case{'s are' if len(machine) > 1 else ' is'} checked by automated tests "
                      "(no video, nothing for QA to do)."]
        else:
            L += ["", "**Also checked by automated tests** (no video, nothing for QA to do):"] + \
                 [f"- {qa_text(c)}: {c.get('result', '')}" for c in machine]
    for t in ts:
        figma = str(t.get("figma", ""))
        lines = checklist_lines(t)
        if lines or figma:
            L += ["", "**Checklist" + (f" ({t['id']})" if not one else "") + ":**"] + [f"- {x}" for x in lines]
            if figma.startswith("http"):
                L.append(f'- Design: <a href="{html.escape(figma, quote=True)}" target="_blank" rel="noopener">Figma</a>')
            elif figma:
                L.append("- Design: no Figma node (" + re.sub(r"(?i)^none\s*:\s*", "", figma) + ")")
    for h in hts:
        L += ["", f"**Test by hand, {h['id']}** ({h.get('device', '')}): {h['steps']}", "", f"**Expected:** {h['expected']}"]
    qs = [x for x in qa.get("questions", []) if mine(x) and audience(x) == "qa" and not x.get("answer")]
    if qs:
        L += ["", "**Question for you:**" if len(qs) == 1 else "**Questions for you:**"] + [f"- {x.get('q')}" for x in qs]
    if not qa.get("report_url"):  # no page to hold the rest: keep it, short, at the end
        rest = [f"- Not in this change: {n.get('item')}" + (f" → {n['ticket']}" if n.get("ticket") else f" ({n.get('why', '')})")
                for t in ts for n in t.get("not_fixed", [])]
        rest += [f"- Depends on {d.get('ticket')} ({d.get('status')})" for d in qa.get("dependencies", [])
                 if not ticket or d.get("for", ticket) == ticket]
        rest += [f"- Question for {x.get('owner')} ({audience(x) or '?'}): {x.get('q')}" for x in qa.get("questions", [])
                 if mine(x) and audience(x) != "qa" and not x.get("answer")]
        rest += [f"- Before release: {r.get('item')}: {r.get('why')}" for r in qa.get("release_blockers", []) if mine(r)]
        rest += [f"- Risk: {r.get('risk')}: {r.get('what')}" for r in qa.get("risks", []) if mine(r)]
        if rest:
            L += ["", "**For the team, not for QA:**"] + rest
    line = proof_line(qa.get("proof", {}), mine)
    dev = ([f"report <{qa['report_url']}>"] if qa.get("report_url") else []) + ([f"machine proof: {line}"] if line else [])
    if dev:
        L += ["", "_For developers: " + "; ".join(dev) + "_"]
    return "\n".join(L) + "\n"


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
    L.append(f"- **Tried on:** {b.get('version', '')} {b.get('channel', '')} {ref_text(b)}, {b.get('bundle', '')}")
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("html"); s.add_argument("qa"); s.add_argument("--ticket"); s.add_argument("--out")
    s = sub.add_parser("comment"); s.add_argument("qa"); s.add_argument("--ticket"); s.add_argument("--status", default="Ready for Test")
    s.add_argument("--mention", action="append", default=[], help="<user id>:<Name>, e.g. the QA who reported it")
    s.add_argument("--out")
    s = sub.add_parser("mr"); s.add_argument("qa"); s.add_argument("--ticket"); s.add_argument("--out")
    s = sub.add_parser("links"); s.add_argument("qa"); s.add_argument("--set", action="append", default=[])
    s = sub.add_parser("publish"); s.add_argument("qa"); s.add_argument("--slug", required=True)
    s.add_argument("--visibility", default="domain"); s.add_argument("--status", default="Ready for Test")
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
            open(os.path.join(d, "comment.md"), "w").write(comment(qa, None, a.status, a.mention))
            print(f"no report page (small change); comment: {os.path.join(d, 'comment.md')}")
            return
        open(out, "w").write(page(qa))
        raw["report_url"] = subprocess.check_output([pub, out, f"{a.slug}-qa-report".lower(), a.visibility], text=True).strip().splitlines()[-1]
        json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)
        qa = load(a.qa)
        open(out, "w").write(page(qa))
        open(os.path.join(d, "comment.md"), "w").write(comment(qa, None, a.status, a.mention))
        print(f"report: {raw['report_url']}\ncomment: {os.path.join(d, 'comment.md')}")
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
    name = {"html": "report", "mr": "mr"}.get(a.cmd, "comment")
    out = a.out or os.path.join(os.path.dirname(qa["_path"]), name + (f"-{a.ticket}" if a.ticket else "")
                                + (".html" if a.cmd == "html" else ".md"))
    open(out, "w").write(text)
    print(out)


if __name__ == "__main__":
    main()
