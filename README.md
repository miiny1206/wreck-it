# wreck-it

*We break it on purpose, so users don't.*

Three Claude Code skills for testing a change on the real system and gating the merge on a verdict from an
agent that did not write the code. They work on any project: web, mobile (iOS, Android, React Native, Expo),
backend services and third-party integrations.

## What it does

- **wreck-it** is the testing method. For one ticket it runs a short lane: risk first, one test table that
  covers what QA asked plus what the change reaches (repro on base, impact, edge cases, crash, perf,
  security, regression), one run on the build QA gets, and a risk note after. For a whole app, a release or
  a service it runs the full loop: signals from production, a model, generated cases (fuzz, properties,
  monkey), charters, a mutation pass so every check is seen going red, a stability pass, perf, and a debrief.
- **verify-gate** is the step between "code done" and merge. A fresh verifier that never saw the fix proves it
  at the exact commit, a second fresh agent reviews the diff, and `verdict.py` refuses a PASS that skips a
  rule: no evidence, stale evidence, a missing row type, a defect parked as "already on base", the verifier
  reviewing itself, a note that admits a gap.
- **decision-log** keeps a reviewable trail for long or unattended runs: one TSV row per decision with a
  pointer to proof, checked against the transcript, then read by a fresh reviewer who flags what the user
  should look at.

## The change flow

One agent per role, so nobody certifies their own work.

| # | Step | Who | Sees |
|---|---|---|---|
| 1 | Rule and test table | the manager (main thread) | ticket, QA comments, the app, the reference (web store, source app) |
| 2 | Missing-case review | a reviewer blind to the fix, on a different model if you have one | ticket, rule, test table, the code base; never the diff |
| 3 | Code and repro | the coder | everything |
| 4 | Code review | a fresh agent | the diff and the test table |
| 5 | Run | a fresh verifier | the build and the test table |
| 6 | Ship | the manager, after asking the user | the verdict |

Hard rules: a case inside the ticket's rule that fails on head is a Fail, whatever the base does. Nobody
parks a defect; anything outside the rule goes to the user. The plan never narrows what gets tested. The
verifier may add rows, never drop one.

## Install

As a plugin:

```
/plugin marketplace add miiny1206/wreck-it
/plugin install wreck-it@wreck-it
```

Or clone and link the skills where the scripts expect them (`~/.claude/skills/<name>/scripts`):

```
git clone https://github.com/miiny1206/wreck-it ~/src/wreck-it
for s in wreck-it verify-gate decision-log; do ln -s ~/src/wreck-it/skills/$s ~/.claude/skills/$s; done
```

With the clone, add the resume hook yourself so a compacted session re-reads its open checklist:

```json
{ "hooks": { "SessionStart": [ { "matcher": "compact", "hooks": [
  { "type": "command", "command": "python3 ~/.claude/skills/wreck-it/scripts/resume-hint.py" } ] } ] } }
```

Needs `python3`, `git`, `ffmpeg` (flash detection) and `rg`. Device work uses whatever driver your project
has (agent-device, Maestro, Playwright, adb, simctl).

## Example prompts

- "Test this fix properly before it goes to QA."
- "Verify the branch and tell me if it can merge."
- "We're releasing tomorrow. Hunt for crashes and slow screens in the app."
- "These five tickets ship in one OTA. Test them as a batch."
- "Run it overnight and log your decisions."

## Configuration

| Variable | Used by | Default |
|---|---|---|
| `WRECKIT_SCENARIOS` | `scenarios.py` | `~/.claude/test-sessions/<repo>/scenarios` |
| `WRECKIT_VARIANT_DIR_RE` | `scenarios.py` | `(?:brands\|variants\|tenants)/([^/]+)/` |
| `WRECKIT_TRANSCRIPT_ROOTS` | `verdict.py`, `code_review.py` | Claude Code and Codex session dirs |
| `WRECKIT_BASE_PHRASES` | `verdict.py` | English phrases that park a defect on base |
| `WRECKIT_LABELS` | `verdict.py` | `~/.config/wreck-it/labels.json`: your own table and risk labels (another language, your tracker's words) mapped onto the English ones; see `skills/verify-gate/labels.example.json` |
| `DEVICE_SLOT_CONFIG` | `device-slot` | `~/.config/device-slot` |
| `ROCKXY_MCP` | `rockxy.py` | the Rockxy app's MCP binary |

## Structure

```text
wreck-it/
├── .claude-plugin/
│   ├── plugin.json
│   └── marketplace.json
└── skills/
    ├── wreck-it/
    │   ├── SKILL.md
    │   ├── references/          attacks, bug patterns, procedures, mobile, web, api, integrations,
    │   │                        security, performance, sources
    │   ├── scenarios-example/   a starter scenario library
    │   └── scripts/             visual_watch.py, scenarios.py, resume-hint.py, device-slot, rockxy.py
    ├── verify-gate/
    │   ├── SKILL.md
    │   └── scripts/             verdict.py, code_review.py
    └── decision-log/
        ├── SKILL.md
        └── scripts/             dlog.py
```

## License

MIT
