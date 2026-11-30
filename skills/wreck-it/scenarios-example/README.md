# Scenario library example

Copy `_all/` into `~/.claude/test-sessions/<repo>/scenarios/` (or point `WRECKIT_SCENARIOS` at a directory in
your repo) and write your own journeys. One file per goal a real user has. `touches:` lists the code globs the
journey passes through, so `scenarios.py pick <base> <head>` can say which journeys a diff needs and which
changed files no journey covers yet. `always: yes` marks the smoke journeys that run on every batch.
Multi-variant codebases (brands, white-label apps, tenants) add one directory per variant next to `_all/`.
