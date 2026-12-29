# qa.json schema

```json
{
 "tickets": [{"id": "APP-153", "kind": "bug", "title": "...", "summary": "one or two sentences QA reads first",
              "story": "As a shopper, I want my cart to stay after sign-in, so that I do not search again.",
              "user_sees": [{"where": "Cart", "before": "Empty after sign-in", "after": "Keeps its products"}],
              "other_apps": "Brand B shares this code: REG-02 (or none: <why>)", "side_effects": "none: <why>",
              "mr": "https://...",
              "fixed": ["..."],
              "not_fixed": [{"item": "...", "ticket": "APP-170"}], "platform_note": "",
              "film_reason": "only when more than 3 cases are filmed: why a machine cannot check them",
              "level": "with levels: small|medium|large|reopen (the team's names)", "level_reason": "",
              "checklist": {"keyboard": "pass: QA-02", "push": "n/a: no push on this screen", "real_device": "hand: HT-1 (a person still does it)"},
              "figma": "https://figma.com/...node-id=... or none: <why>",
              "design": {"file": "optional: ~/Downloads/shop.fig, for design_check.py", "node": "31:5448, when not the link's",
                         "skip": {"31:5473": "the phone's own dialog"},
                         "differences": [{"text": "a text of the design", "why": "..."}, {"match": "a regex", "why": "product names"}]}}],
 "headline": "One or two sentences on what is true now.",
 "platforms": ["ios", "android"],
 "build": {"version": "6.2.8 (24)", "channel": "local|ota|binary|deploy", "ref": "filled by shipped, or the QA build id",
           "ships": "ota|binary|deploy|none", "ships_reason": "only when overriding `verdict.py ships`",
           "fingerprint": {"ios": {"base": "<hash>", "head": "<hash>"}, "commits": "<base>..<head>", "deps_installed": true},
           "same_as": {"env": "CI env vault, staging", "runtime": "6.2.8", "config": "release", "compare": "optional: SAME"},
           "toolchain": {"tsc": "5.9.2 (only what `prove` does not log: it logs node, bun, python3, go, ...)"},
           "bundle": "bundle id and which store/staging", "commit": "<sha>", "base": "<base sha>",
           "qa_build": "the build QA installs, filled when it is out: staging 6.2.8 (27), iOS and Android",
           "contains": ["APP-153"], "missing": ["what QA might expect that is not in it"]},
 "proof": {"command": "bun run --filter app test -- cart", "cwd": "/path/to/repo/subdir (mapped into the worktree)",
           "quick": "optional: the tests near the change, for `prove --quick` between fixes",
           "not_used": {"mutation": "optional: why a technique was left out, printed in the report"},
           "setup": "optional: runs once in the worktree before the tests", "clone": ["optional ignored paths to clone"],
           "repro": [{"ticket": "APP-153", "test": "file::name", "command": "bun run jest cart.test.ts -t 'keeps owner'",
                      "files": ["src/cart/cart.test.ts"], "expect": "Expected.*owner",
                      "fix_files": ["src/cart/useCart.ts"]}],
           "techniques": [{"name": "model", "target": "...", "runs": 1000, "seed": 42, "result": "pass", "found": "",
                           "files": ["optional: the test files, read for fixed waits"]},
                          {"name": "differential", "runs": 2000, "against": "pricing at build.base", "result": "pass"},
                          {"name": "authz", "roles": ["anon", "tenant A", "tenant B"], "routes": 31, "denied": 62,
                           "routes_from": "the router's route list at the commit", "result": "pass"}],
           "sleep_allowed": {"e2e/flush.test.ts": "only when a real external process must finish: why"},
           "skipped_tests": {"src/cart/cart.test.ts": "why a skip, todo or only in a changed test file stays"},
           "authz_none": "only with authz_paths: why this route change needs no matrix",
           "mutation": {"tool": "stryker", "files": ["..."], "killed": 40, "total": 44, "score": 91,
                        "survivors_note": "4 equivalent", "survivors_unexplained": 0},
           "suites": "app 412/412"},
 "cases": [{"id": "REPRO-01", "ticket": "APP-153", "kind": "Repro", "shows": "...", "qa_text": "the same in screen words, for QA", "expected": "...",
            "needs": ["optional: what it depends on, e.g. real order; doctor.py answers it"],
            "result": "Pass", "grid": "grids/REPRO-01.json",
            "ios": "clips/REPRO-01-ios.mp4 (a clip, only with video_reason)", "android": "not filmed: shared JS, same code path",
            "video_reason": "the bug is in the swipe",
            "before": "Repro only: the raw recording or a screenshot of the bug on base, shot while reproducing it",
            "note": "", "watch_note": "only what QA must know to read this video right (a relaunch by the driver)",
            "stills": [{"src": "zoomed frame of evidence too small in the video", "caption": "status bar icon"}],
            "from_proof": "Edge only: the counterexample that showed the risk",
            "caller": "Regression only: the other caller of the shared code",
            "no_ota": "Regression only: why this case runs on a build the OTA does not reach (another app)"},
           {"id": "M-01", "ticket": "APP-153", "kind": "Machine", "shows": "...", "expected": "...",
            "covered_by": "the test in proof.command that checks it", "result": "Pass"}],
 "qa": {"setup": ["Switch the phone to Dutch", {"text": "Open the app once before the push", "ticket": "APP-153"}],
        "hand_tests": [{"id": "RD-1", "device": "iPhone", "ticket": "APP-153",
        "steps": "...", "expected": "...", "why": "push delivery needs a real phone"}]},
 "not_checked": [{"what": "real iPhone", "who": "a person's name or role", "why": "none here", "ticket": "APP-153"}],
 "questions": [{"q": "...", "owner": "a person's name", "audience": "qa|product|dev|customer",
                "ticket": "APP-153", "answer": ""}],
 "side_defects": [{"what": "...", "ticket": "APP-171 (or fixed_in)", "fixed_in": "commit sha, when fixed in a commit of its own",
                   "for": "APP-153", "pre_existing": false}],
 "dependencies": [{"ticket": "APP-52", "status": "Need Info", "note": "..."}],
 "changes": [{"area": "Cart create", "ticket": "APP-153 (or tickets: [...]; none = every ticket)",
              "root_cause": "why it broke, or what was missing for a task", "fix": "what the code does now",
              "behavior_change": "what a user or merchant notices, or none: <why>"}],
 "risks": [{"risk": "...", "what": "what happens if it comes true", "severity": "low|medium|high",
            "mitigation": "what limits it", "evidence": "the test, case or run that shows it, or none: <why>",
            "ticket": "APP-153"}],
 "rollout": {"target": "main", "plan": "through the integration environment, then production",
             "notes": ["how to turn it off or roll it back"]},
 "release_blockers": [{"item": "publish package x", "why": "CI of every brand fails without it"}],
 "regression_summary": "No regression found. ...",
 "regression": [{"code": "shared code changed", "effect": "effect on other callers or brands"}],
 "reviews": [{"reviewer": "QA lead", "verdict": "Pass with conditions", "points": "where each point stands now"}],
 "bugs_found": [{"id": "B1", "bug": "...", "severity": "High", "status": "Fixed"}],
 "writer": "<writer session or agent id>"
}
```

Empty lists are fine and say "I looked". Missing keys fail the gate. `verdict.py status` prints the
next steps in this order before what is missing; after a context compaction, follow that list.

## Changes and risks

The reviewer of the merge request reads `changes` and `risks` (`report.py mr`), so the gate asks for them at
both stages. Before writing `risks`, answer these; an answer that leaves something open is a risk:

- Do the new tests run offline and alone, or do they need DNS, a clock, another test's state?
- Does the fix reuse the mechanism the code already has (a lock, a queue, a cache), or add a second one that
  can race with it?
- Was it compared on real stored data, old and new result side by side, not only on fixtures?
- Where else does the same mistake live? Name what was searched, and whether a lint rule can stop the next one.
- Is the target branch right, and does it pass the integration environment first or go straight to production?
