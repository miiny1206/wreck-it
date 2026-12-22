# Handoff: report and comment

**Small or large.** `--report auto` (the default) decides:

Grid pages always go to the publisher (a tracker downloads an attached .html instead of showing it); the
case row links them, opened in a new tab.

- **Small** (at most 5 cases, at most 1 hand test, at most 2 `bugs_found`, one ticket, no reviews or release
  blockers): no page.
  The clips and stills are attached to the ticket (`--attach`), and each one is alone in its table cell, so it
  plays inline in the comment; with `"comment_clips": "link"` in `config.json` each clip is instead a link that
  opens the video in a new tab. The comment is the whole handoff.
- **Large**: a report page (`report.html`, summary and
  figures, scope, cases with a video per platform, hand tests, regression, before release, risks,
  machine tests with bugs found, reviews, open questions), uploaded through the publisher, plus a
  short comment that links it. Without `--attach`, clips and stills go to the publisher as well. A rerun uploads only files that changed.

Mention the person who has to act: the QA who reported the ticket (its author, or the Reporter
field), and the owner of each open question. `--mention <user id>:<Name>` puts them at the top.

The comment also carries the ticket's check level, its checklist answers (`Keyboard: ✅ (C2)`, `Push: N/A
(why)`), the design link and side defects marked `pre_existing` (seen during testing, there before this
change, filed as their own ticket).

Post `comment.md` on the ticket and move the status. The comment and the report are in the
language set in `~/.config/wreck-it/config.json` (default English; the gate rejects other text when
`language` is `en`). The reader is a QA who does not read code: no tool, protocol, event or commit names
in what they read, and no machine-proof numbers. Write `tickets[].summary`, `cases[].qa_text` (falls back
to `shows`), setup, hand-test steps and side-defect `what` in the words the app shows on screen. The
comment, in this order: mentions, status and what changed for the user; **Build to test** (the build
number QA installs, nothing else); **What QA does** (watch the videos, or which hand tests); **Before you
start** (setup); defects filed during testing; one table of the filmed cases, where watch notes sit in the
case's row and each still is a row of its own (never a loose image); one line counting the cases only a
machine checks; hand tests; questions for QA; one italic footer for developers (report link, machine
proof). Review findings, dependencies, signing, risks, release blockers, not-fixed items and questions for
anyone else are on the report page, never in the comment. In a batch, each ticket's comment holds only
its items (tag questions, risks and hand tests with `ticket`, dependencies and side defects with `for`).

**The report page is read by the whole organisation.** Write it in a neutral voice: no first person, no
"you", and no one's name or form of address in headings or text ("Answers to review questions", not
"Answers to <reviewer>'s questions"; "waived by the product owner", not a name). A decision states its role
and date. Keep every status line current on each republish: an MR that was closed, replaced or merged is
named in its new state, never still "waiting for review". When the change alters how stored content
renders, the report counts the effect on production data read-only before the deploy and states its
coverage (items read, items the account could not open) next to the result; ship the script so a reviewer
with wider access can rerun it. A setting checked by behaviour instead of by reading its configuration says
so ("checked by reusing an old token", not "the setting is off").

**The merge request.** `report.py mr qa.json [--ticket X]` writes its description for the reviewer, who does read
code: (1) per change group the root cause, the fix and what a user notices; (2) commands with their result,
toolchain versions, repro on base and on the fix, the build and store it was tried on, the cases with links;
(3) each risk with severity, mitigation and evidence; (4) the report link and the rollout. What `qa.json` does
not say is printed as "not stated". In a batch with one branch per ticket, run it once per ticket.
