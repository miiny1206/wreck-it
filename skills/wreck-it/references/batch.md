# Batches, unattended runs, resuming

**Batch** only tickets that ship the same way: a native change rebuilds and reshoots every ticket with it. Use one
`qa.json`, with `ticket` on each case, and one device per platform for the whole run. Build and Smoke run once. Move
finished tickets as soon as their OTA or build is out; do not hold them back. `report.py --ticket X` and
`verdict.py check <sha> --for resolve --ticket X` work per ticket.

Give each ticket a branch of its own off the main branch, never stacked. A ticket the gate returns twice leaves the
batch, so the others can go.

At the end, `reflect.py --run <session>` shows what the gate refused and how long the proofs ran. Propose a fix for the
top reason, and the removal of a rule that caught nothing real.

**Unattended.** Keep a `decision-log`. Decide what can be undone and log it. A question for a person goes in
`questions`, and the run goes on with the rest. Log and skip a step stuck for 30 minutes. Ask `device-slot` before
booting a device or building. Stop at the first step that needs the user, usually shipping after the
ready PASS. End with that one step and the command that follows it.

**One skill version per run.** Do not pull or edit the skill during a run, unless a hole lets a wrong PASS through.

## Resuming

Run `python3 $V status <session>/qa.json` and follow it, not a summary. If a file of the fix changed since
`build.commit`, prove again.
