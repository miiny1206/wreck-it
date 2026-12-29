# Handoff: report and comment

```bash
python3 $V record qa.json --stage ready --verifier <verifier id>
python3 $S/report.py publish qa.json --slug <slug> --attach <TICKET> --mention "<user id>:<name>"
python3 $S/report.py mr qa.json          # the merge request description, for a reviewer who reads code
```

`report.py` chooses between a comment and a report page and puts everything in order. In a batch, `--ticket X`
limits the output to one ticket. Mention the QA who reported the ticket and the owner of each open question.

**What the comment needs** in each ticket, so a reader without context follows it: `story` (As a shopper, I want ..., so
that ...), `user_sees` (where, before, after), `other_apps`, `side_effects`, `mr`; and for the run `not_checked` (what,
who, why) and `risks`. `report.py comment` prints the sentences to rewrite: rewrite them in `qa.json`, not in the comment.

**What QA reads** (`summary`, `qa_text`, setup, hand tests, side defects): the words the app shows on screen. No tool,
event or commit names. The language is set in `config.json`.

**What the whole organisation reads** (the report page):

- Neutral voice: no "I" or "you", no names in headings or text. A decision states its role and date.
- Every status is current on each republish. A merged or closed merge request is never "waiting for review".
- When the change alters how stored content renders, count the effect on production data, read-only, before the
  deploy. State the coverage next to the result and ship the script.
- A setting checked by its behaviour says so ("checked by reusing an old token", not "the setting is off").
