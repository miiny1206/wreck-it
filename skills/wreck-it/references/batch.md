# Batches, unattended runs, skill version

With `ota_first`, a batch is one OTA: a few tickets, moved to Ready for Test as soon as it is out. Do not
hold finished tickets back to hand them over together. `ready_limit` caps how many wait for QA; past it,
cross-check another developer's ticket before handing over more.

Batch only tickets that ship the same way. A native change in one ticket (a plugin, an extension,
signing) rebuilds the build and refilms every ticket in it; JS-only tickets go in their own batch and
reach Ready while the native one is still building. `verdict.py status` says so when a batch's
`fix_files` mix the two. Keep native setup outside the run (Apple IDs, profiles, store config): do it
before the build, not between clips.

One `qa.json` with every ticket in `tickets` and `ticket` on each case. Build, smoke and the crash
watcher run once. Keep one device per platform up for the whole batch. Split verifiers by area
(cart, account, push), never one per ticket. `report.py html --ticket APP-153` and
`report.py comment --ticket APP-153` give each ticket its own page and comment;
`verdict.py check <sha> --for resolve --ticket APP-153` gates each one; several sessions on one
commit each keep their own verdict, and `check` without `--ticket` needs every ticket on it to pass.

## Unattended runs

A run that reaches the ready PASS is done for the night even when the build is not out yet: the comment
and report are drafted, and the last message names the one thing the user does (publish the OTA, or build
and upload binary X), then the `shipped` command that finishes it. Keep a `decision-log`. Decide cheap things yourself and log them. A question only a person can
answer goes in `questions` and the run continues with the rest. A step stuck for 30 minutes is
logged and skipped, not retried all night. Devices: ask `device-slot` before booting or building.

## One skill version per run

A run finishes on the wreck-it version it started with; `proof.log` records it (`wreckit=`). Pull or edit
the skill between runs, not during one: each mid-run change means reworking `qa.json` and proving again.
A hole found mid-run goes into the decision log and is fixed after the run, unless it lets a wrong PASS
through.

## Resuming

`python3 $V status <session>/qa.json` prints what is still missing. That list, not a summary, is
the next step. If HEAD moved since `build.commit`, rerun the proof; clips stay valid when the new
commits don't touch the files of the fix (the gate checks this).
