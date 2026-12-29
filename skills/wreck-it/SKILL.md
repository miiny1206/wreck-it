---
name: wreck-it
description: "Test or verify a fix, ticket, diff, branch, release, app or service on the real system, and hand QA something they can act on without asking back. Use for \"test this properly\", \"verify the fix\", \"test before QA\", \"ready for test\", \"before release\", flaky tests, or finding bugs in a whole app or release (hunt mode). Performance and security testing only when the user asks for it."
---

# wreck-it

A ticket is done when its `qa.json` holds machine proof, evidence from a release build of the commit and a handoff, and
`verdict.py` passes. The script holds the rules: `python3 $V status qa.json` prints the next step and what is
missing. Follow that output; do not work from memory or from a summary.

`S=~/.claude/skills/wreck-it/scripts`, `V=~/.claude/skills/verify-gate/scripts/verdict.py`. Session dir:
`~/.claude/test-sessions/<repo>/<ticket or batch>/`. Team config: `~/.config/wreck-it/`. Every script has `-h`.

## The goal, and how to decide

QA does not send the ticket back, the gate passes on the first try, and the user hears of a surprise from you first.
The scripts hold what must be true; how you get there is yours. When a case fits no rule here:

- **What the customer decided stays theirs**: scope, design, texts, data. Build that. A better idea is a question to
  them, not a change.
- **Nothing differs in silence.** You may leave the ticket, the design or a rule here when that serves the goal. Say so
  where QA and the reviewer read it, with the reason. A code comment is not that place.
- **Expected comes from outside the code**: the ticket, the design, the web store, a named person. Write it before you
  run the case, and never compute it with the code under test.
- **Fix the rule, not the examples.** State the rule behind the ticket's examples in one sentence and search for every
  place that produces it.
- **Report what you saw.** No result without a run behind it. When a check fails, first rule out the wrong build,
  account or tool.
- **The cheapest proof that would convince a doubter.** Counts, inputs and orders go to a test; shoot what a person must
  see.
- **Decide what can be undone.** What cannot be undone, or only a person can answer, goes to that person now. A
  misbehaviour you saw is a defect, not a question: confirm it, file it, list it in `side_defects`.

## Order

1. **Reproduce** a bug on base and record it then (`case.before`).
2. **Fix**, with the proof tests; `prove --quick` between fixes. Run `/deslop` on the diff, commit.
3. **Doctor**: `doctor.py qa.json --write` hands what this setup cannot run to a person.
4. **Prove and shoot** the same commit, side by side when the machine can take it: `python3 $V prove qa.json`, and the
   cases on a local release build (`references/evidence.md`). A new commit makes the old shots too old.
5. **Record, then ship** as an OTA or a build, whichever the diff needs (`references/shipping.md`), and publish the
   comment (`references/handoff.md`).

Who verifies, when the code is reviewed, and what a small change may skip, is in the verify-gate skill.

## Proof

A bug has a repro test, red on base and green on the fix. Beyond that, choose the technique that would catch this
kind of bug: model, simulation, property, fuzz, metamorphic, golden, contract, differential, authz or mutation.
Copy and layout need none (`techniques_none`). `references/procedures.md` has each one in depth.

## Read when it applies

- `references/qa-json.md`: the schema. `references/config.md`: the team rules.
- `references/batch.md`: several tickets in one build, unattended runs, resuming.
- `references/hunt.md`: a whole app, a release, "find bugs in X". `references/bug-patterns.md`: where bugs cluster.
- `references/mobile.md`, `web.md`, `api-backend.md`, `integrations.md`: drivers and oracles per platform.
- `references/performance.md`, `security.md`, `attacks.md`: only when the user asks for that test.
