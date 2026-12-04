#!/usr/bin/env python3
"""Render what QA reads from qa.json: a report page (html-kit v2) and the ticket comment.

  report.py html    <qa.json> [--out report.html]     the QA report; every case row links its clips
  report.py comment <qa.json> [--ticket APP-1] [--status "Ready for Test"] [--out comment.md]
  report.py links   <qa.json> --set <CASE>-<platform>=<url> ...   store uploaded clip links in qa.json
  report.py publish <qa.json> --slug <prefix> [--visibility domain]
        uploads every clip, then the report, through $WRECKIT_PUBLISH (default ~/.config/wreck-it/publish.sh:
        `publish.sh <file> <slug> <visibility>` prints the link), stores the links, writes comment.md

A clip cell shows its link once `links` has it, else the file name. "not filmed: <why>" is printed as
"not filmed" with the reason in the row's note, so QA sees at a glance which
platform has a video and why the other one does not.
"""
import argparse
import html
import json
import os
import re
import sys

NOT_FILMED = re.compile(r"^not filmed\s*[:(—-]\s*(.*?)\)?$", re.I)
E = html.escape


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


def tickets_of(qa, ticket):
    ts = qa.get("tickets", [])
    return [t for t in ts if not ticket or t["id"] == ticket]


def cases_of(qa, ticket):
    one = len(qa.get("tickets", [])) == 1
    return [c for c in qa.get("cases", []) if not ticket or one or c.get("ticket") == ticket]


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
    title = " + ".join(t["id"] for t in ts) + ": " + (ts[0].get("title", "") if len(ts) == 1 else "QA report")
    filmed, passed = counts(qa, cases)
    s = [f'<x-section heading="Summary"><p>{E(qa.get("headline", ""))}</p>',
         '<x-kpi-group>',
         f'<x-kpi heading="Cases passing" value="{passed}/{len(cases)}"></x-kpi>',
         f'<x-kpi heading="Videos ({" + ".join(PLAT.get(p, p) for p in plats(qa))})" value="{filmed}"></x-kpi>']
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

    # cases
    rows = []
    for c in cases:
        cells = []
        notes = [c.get("note", "")] if c.get("note") else []
        for p in plats(qa):
            v, why = cell(qa, c, p)
            if v:
                cells.append(f'<x-link href="{E(v)}">{PLAT.get(p, p)}</x-link>' if v.startswith(("http", "/api/")) else E(os.path.basename(v)))
            else:
                cells.append("not filmed")
                if why:
                    notes.append(f"{PLAT.get(p, p)} not filmed: {why}")
        shows = f"{E(c.get('shows', ''))}<br><x-text color=\"muted\">Expected: {E(c.get('expected', ''))}</x-text>"
        if notes:
            shows += "".join(f'<br><x-text color="muted">{E(n)}</x-text>' for n in notes)
        rows.append([E(c["id"]), shows, chip(c.get("result", ""))] + cells)
    s.append(f'<x-section heading="Cases" description="Each video: the app on the left, requests on the right, '
             f'the step and counters at the bottom, a result card at the end.">'
             f'{table(["Case", "What it shows", "Result"] + [PLAT.get(p, p) for p in plats(qa)], rows)}'
             f'<p>Build: {E(b.get("version", ""))}, {E(b.get("channel", ""))} {E(b.get("ref", ""))}, '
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
        body.append("<p>Setup:</p><ul>" + "".join(f"<li>{E(x)}</li>" for x in q["setup"]) + "</ul>")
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
    sect("risks", "Risks", ["Risk", "What happens"], lambda x: [E(x.get("risk", "")), E(x.get("what", ""))])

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
    sect("side_defects", "Side defects", ["What", "Ticket"], lambda x: [E(x.get("what", "")), E(x.get("ticket", ""))])
    sect("dependencies", "Depends on", ["Ticket", "Status", "Note"],
         lambda x: [E(x.get("ticket", "")), E(x.get("status", "")), E(x.get("note", ""))])
    sect("questions", "Open questions", ["Question", "Owner", "Answer"],
         lambda x: [E(x.get("q", "")), E(x.get("owner", "")), E(x.get("answer") or "open")])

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


def comment(qa, ticket=None, status="Ready for Test", mentions=()):
    ts = tickets_of(qa, ticket)
    cases = cases_of(qa, ticket)
    b = qa.get("build", {})
    pr = qa.get("proof", {})
    q = qa.get("qa", {})
    mine = lambda x: not ticket or not x.get("ticket") or x.get("ticket") == ticket  # untagged items concern every ticket
    hts = [h for h in q.get("hand_tests", []) if mine(h)]
    filmed, passed = counts(qa, cases)
    L = [(" ".join(mention(m) for m in mentions) + " ") if mentions else ""]
    L[0] += f"**{status}.** {qa.get('headline', '')}"
    L.append("")
    if qa.get("report_url"):
        L.append(f"- QA report: {qa['report_url']}")
    L.append(f"- {len(cases)} cases, {filmed} videos ({' + '.join(PLAT.get(p, p) for p in plats(qa))}): "
             f"{passed}/{len(cases)} pass. Build {b.get('version', '')} ({b.get('channel', '')} {b.get('ref', '')}), "
             f"commit {b.get('commit', '')[:10]}." + (" Each row in the report links its videos." if qa.get("report_url") else ""))
    if b.get("qa_build"):
        L.append(f"- QA build: {b['qa_build']}.")
    for t in ts:
        if t.get("fixed"):
            L.append(f"- Fixed: {'; '.join(t['fixed'])}.")
        for n in t.get("not_fixed", []):
            L.append(f"- Not in this change: {n.get('item')}" + (f" → {n['ticket']}" if n.get("ticket") else f" ({n.get('why', '')})"))
    if hts:
        L.append(f"- **QA watches the videos and tests {len(hts)} case{'s' if len(hts) > 1 else ''} by hand** (steps below).")
    else:
        L.append("- **QA only watches the videos.** No hand test needed.")
    if q.get("setup"):
        L.append(f"- Setup: {'; '.join(q['setup'])}.")
    bits = []
    if pr.get("repro"):
        bits.append("repro test fails on base and passes on head")
    for x in pr.get("techniques", []):
        bits.append(f"{x.get('name')} on {x.get('target')}" + (f" ({x['runs']} runs)" if x.get("runs") else ""))
    mu = pr.get("mutation")
    if mu and mu.get("score") is not None:
        bits.append(f"mutation {mu['score']}% on the changed files")
    if bits:
        L.append(f"- Machine tests: {'; '.join(bits)}." + (f" Unit tests: {pr['suites']}." if pr.get("suites") and not ticket else ""))
    if qa.get("bugs_found"):
        L.append(f"- Found on the way: " + "; ".join(f"{x.get('bug')} ({x.get('status')})" for x in qa["bugs_found"]) + ".")
    L += ["", "| Case | Test case | Result | " + " | ".join(PLAT.get(p, p) for p in plats(qa)) + " |",
          "|---|---|---|" + "---|" * len(plats(qa))]
    for c in cases:
        cells = []
        for p in plats(qa):
            v, _ = cell(qa, c, p)
            if v and v.startswith("/api/"):  # an attachment of this ticket: image syntax alone in a cell plays inline
                cells.append(f"![{c['id']}-{p}]({v})")
            elif v and v.startswith("http"):
                cells.append(f"[video]({v})")
            else:
                cells.append(os.path.basename(v) if v else "not filmed")
        L.append(f"| {c['id']} | {c.get('shows', '')} | {c.get('result', '')} | " + " | ".join(cells) + " |")
    for h in hts:
        L += ["", f"**{h['id']} ({h.get('device', '')})**: {h['steps']}", f"Expected: {h['expected']}"]
    extra = []
    for s in [x for x in qa.get("side_defects", []) if not ticket or x.get("for", ticket) == ticket]:
        extra.append(f"- Side defect: {s.get('what')} → {s.get('ticket')}")
    for d in [x for x in qa.get("dependencies", []) if not ticket or x.get("for", ticket) == ticket]:  # its "ticket" names the dependency itself
        extra.append(f"- Depends on {d.get('ticket')} ({d.get('status')}){': ' + d['note'] if d.get('note') else ''}")
    for x in [x for x in qa.get("questions", []) if mine(x)]:
        extra.append(f"- Question for {x.get('owner')}: {x.get('q')}" + (f" Answer: {x['answer']}" if x.get("answer") else " (open)"))
    for r in [x for x in qa.get("release_blockers", []) if mine(x)]:
        extra.append(f"- {r.get('item')}: {r.get('why')}")
    for r in [x for x in qa.get("risks", []) if mine(x)]:
        extra.append(f"- Risk: {r.get('risk')}: {r.get('what')}")
    if extra:
        L += ["", "**Open before release / outside what QA tests:**"] + extra
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("html"); s.add_argument("qa"); s.add_argument("--ticket"); s.add_argument("--out")
    s = sub.add_parser("comment"); s.add_argument("qa"); s.add_argument("--ticket"); s.add_argument("--status", default="Ready for Test")
    s.add_argument("--mention", action="append", default=[], help="<user id>:<Name>, e.g. the QA who reported it")
    s.add_argument("--out")
    s = sub.add_parser("links"); s.add_argument("qa"); s.add_argument("--set", action="append", default=[])
    s = sub.add_parser("publish"); s.add_argument("qa"); s.add_argument("--slug", required=True)
    s.add_argument("--visibility", default="domain"); s.add_argument("--status", default="Ready for Test")
    s.add_argument("--report", choices=["auto", "yes", "no"], default="auto")
    s.add_argument("--attach", help="ticket ref: clips become attachments of the ticket and play inline in the comment")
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
        d = os.path.dirname(qa["_path"])
        for c in raw.get("cases", []):
            for p in plats(qa):
                v = c.get(p, "")
                if not v or NOT_FILMED.match(v) or v.startswith(("http", "/api/")):
                    continue
                key = f"{c['id']}-{p}"
                f = v if os.path.isabs(v) else os.path.join(d, v)
                slug = f"{a.slug}-{key}".lower()
                if a.attach:
                    att = os.path.expanduser(os.environ.get("WRECKIT_ATTACH", "~/.config/wreck-it/attach.sh"))
                    url = subprocess.check_output([att, a.attach, f], text=True).strip().splitlines()[-1]
                else:
                    url = subprocess.check_output([pub, f, slug, a.visibility], text=True).strip().splitlines()[-1]
                links[key] = url
                print(f"{key}: {url}")
        json.dump(raw, open(a.qa, "w"), indent=1, ensure_ascii=False)
        qa = load(a.qa)
        out = os.path.join(d, "report.html")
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
    text = page(qa, a.ticket) if a.cmd == "html" else comment(qa, a.ticket, a.status, a.mention)
    out = a.out or os.path.join(os.path.dirname(qa["_path"]), ("report" + (f"-{a.ticket}" if a.ticket else "") + ".html")
                                if a.cmd == "html" else ("comment" + (f"-{a.ticket}" if a.ticket else "") + ".md"))
    open(out, "w").write(text)
    print(out)


if __name__ == "__main__":
    main()
