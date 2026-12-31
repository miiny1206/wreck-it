# Team rules (`~/.config/wreck-it/config.json`)

All optional. Without `evidence: "grid"`, a case may use a grid or a clip, and a clip needs no
`video_reason`. The gate reads them.

| Key | What it does |
|---|---|
| `evidence: "grid"` | A screenshot grid is the default evidence; a clip needs `video_reason` |
| `video_max_seconds` | The longest recording a clip may hold; `film.py compose` refuses a longer one |
| `levels` | File (or object) of check levels: `levels.<name>` with `rank`, `label`, `platforms` (`all` or a number), `video` (false: none), `figma` (compare with the design), `checklist` (item keys or `all`); `items` (key: label QA reads); `diff_needs` (the level a native, dependency or `large_paths` diff needs); `by_hand` (items a person checks, e.g. a real phone: `pass:` names a `qa.hand_tests` id) |
| `ready_limit: {max, cmd}` | At most `max` tickets per project waiting for QA (the project is the id's key prefix, MD-12 -> MD); `cmd <ticket ids>` prints the ids already in Ready for Test and fails on an id it can not place |
| `needs` | What a case may depend on (`cases[].needs`) and how `doctor.py` answers it: `{"cmd": "..."}` (exit 0 = there), `"yes"`, or `"hand: <why>"` (a person always does it) |
| `design_files` | `{"<figma file key>": "~/designs/shop.fig"}`: tickets that link to this file are compared with it by `design_check.py` |
| `comment_requires` | What each ticket must say before Ready: any of `story`, `user_sees`, `other_apps`, `side_effects`, `mr`, `not_checked`. A list for every ticket, or one per level: `{"small": ["user_sees"], "*": ["story", "user_sees"]}` |
| `reviewers` | Who reads the diff when a review is due, one fresh agent each: a list of texts naming the model and how to start it. Two models from different makers miss different bugs. `code_review.py brief` prints the list |
| `guard_merge` | `["group/repo"]`: `guard.py`, set as a hook, stops a merge there that has no PASS |
| `authz_paths` | A regex over file paths (routes, handlers, policies). A diff that touches a matching non-test file needs an `authz` technique in `proof.techniques`, or `proof.authz_none` with why |
| `ota_first: true` | Only for a team that wants the evidence on the published OTA itself (default: a local release build). The OTA is published first and the evidence is shot on it; `shipped` comes before the ready record |
| `ota_publish: "auto"` | The agent publishes the OTA without asking (default: ask the user) |
| `fingerprint: {cmd, cwd, json_path, platforms, install}` | `verdict.py ships --write` runs `cmd` (with `{platform}`) in worktrees of base and head; a changed hash means a binary. The worktrees get the current checkout's deps, so a dependency change is seen only when `install` (e.g. `bun install --frozen-lockfile`) runs in each first. An unchanged hash clears a dependency-only diff for an OTA (with `install`), never a diff with native, plugin or patch files: the fingerprint does not hash every plugin's code (a plugin can patch a pod and keep the same fingerprint). The result is stored with the commits it was taken on; another base or commit means run it again |
