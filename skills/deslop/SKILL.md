---
name: deslop
description: Remove AI-generated code slop from the current branch's diff and clean up code style. Use before a commit or before handing a change to a verifier.
---

<!-- Adapted from cursor/plugins cursor-team-kit/skills/deslop (MIT License, Copyright (c) 2026 Cursor). -->

# Remove AI code slop

Check the diff against the base branch and remove AI-generated slop introduced in the branch.

## Focus areas

- Extra comments that are unnecessary or inconsistent with local style
- Defensive checks or try/catch blocks that are abnormal for trusted code paths
- Casts to `any` used only to bypass type issues
- Deeply nested code that should be simplified with early returns
- Other patterns inconsistent with the file and surrounding codebase

## Guardrails

- Keep behavior unchanged unless fixing a clear bug.
- Prefer minimal, focused edits over broad rewrites.
- Rerun the tests that cover the changed files afterwards.
- Keep the final summary concise (1-3 sentences).
