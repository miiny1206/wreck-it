# wreck-it

*We break it on purpose, so users don't.*

Three Claude Code skills for testing a change on the real system and handing QA something they can
act on without asking back. They work on web, mobile (iOS, Android, React Native, Expo), backend
services and third-party integrations.

## v2: three outputs per ticket, checked by a script

| Output | What it is | Made by |
|---|---|---|
| Proof | A repro test that fails on base and passes on the fix, plus the technique that fits the bug (model, property, fuzz, metamorphic, golden, contract) and mutation on the changed files | the writer writes it; a fresh verifier runs it with `verdict.py prove` |
| Evidence | A few cases per ticket on a release build of the commit. A screenshot grid (before, after and design side by side, per state and device) for most cases; a clip for a bug in an interaction, showing the app, the requests, the current step, counters and a result card | `grid.py`; `film.py` + `wire_log.py` (mitmproxy) |
| Handoff | Scope fixed / not fixed, build, platforms, side defects with tickets, questions with owners, setup, hand tests, dependencies | `qa.json`, checked by `verdict.py`, rendered by `report.py` |

The ticket comment starts with the user story and what the user saw before and sees now, then what QA does, the
evidence and the risks. A larger change also gets a report page in tabs: the first one opens on the numbers (repro
tests red then green, fuzz inputs, property runs, mutants killed), the others hold screens, tests by technique, risks,
QA and changes. `report.py mr` writes the merge request description for the reviewer from the same file: what changed
and why, how it was tested, risks with their evidence, the report and the rollout.

v1 asked agents to fill long test tables and review each other. In practice the tables grew to hundreds
of rows, one gate in five was waived, and QA still asked back before testing, about the handoff rather
than missing cases. v2 moves the volume to machine tests, keeps the device time for a few clips that
explain themselves, and turns every question QA used to ask into a check.

## Skills

- **wreck-it**: the goal, how to decide, the order, the `qa.json`
  schema, batches and hunt mode (`references/hunt.md`) for whole apps and releases.
- **verify-gate**: the fresh verifier's contract and `verdict.py` (`prove`, `status`, `record`, `check`,
  `waive`), `doctor.py` (can this setup run every case?) and `reflect.py` (what the gate refused, how many rounds). `guard.py` is a hook that stops a merge without a PASS.
- **decision-log**: a reviewable trail for long or unattended runs.
- **deslop**: removes AI code slop from a branch's diff before a commit or a handoff. Adapted from Cursor's
  `cursor-team-kit` (MIT).

## Setup

Symlink `skills/*` into `~/.claude/skills/`. Team details live outside the skills, in
`~/.config/wreck-it/`:

- `publish.sh <file> <slug> <visibility>`: uploads a clip or report and prints its link.
- `attach.sh <ticket> <file>`: attaches a clip to the ticket and prints its link (played inline, or linked to
  open in a new tab with `"comment_clips": "link"` in `config.json`).
- `stub-hosts`: a regex of third-party hosts answered locally while filming.
- `smoke-<app>.md`: the app's smoke journey.
- `config.json`: language, platforms and `kit_url` (the html-kit base URL the report page and the grid pages load), plus the
  optional team rules (grid evidence, video length, check levels, Ready for Test limit, OTA first,
  fingerprint), listed in `skills/wreck-it/references/config.md`.

Needs Python 3.10+, `uv` (for `film.py`'s Pillow), `ffmpeg`, and `mitmproxy` for request capture.

## License

MIT
