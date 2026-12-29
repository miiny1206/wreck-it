# Build and shipping

`verdict.py ships qa.json --write` says what QA gets: `ota`, `binary`, `deploy` or `none`.

**Shoot on a local release build of the exact commit**, made with CI's env source, the release config and the runtime of
QA's binary. It does not matter for the shots how the change ships, so never wait for an OTA or an upload.

- Before the first shot, `env_compare.py <local env> cmd:<CI's env pull>` must print SAME. A flag compiled into the
  JS is invisible to `build_compare.py`.
- The app's version screen comes first in the evidence. With OTA on, it must show the embedded bundle, not a
  downloaded update.

**Ship after the ready PASS.** It is the same commit, so nothing is shot again; `shipped` checks that what QA gets is
that build:

- `ota`: publish if the user said so, else ask. Then `shipped`.
- `binary`: first check that every signed target in the diff (new extension, bundle id, entitlement) has store
  credentials in the build service, the way CI checks them. A local build cannot catch a missing one. Then tell the
  user the version, build number and brands, and stop. When it is up: `shipped` with the file, or with `--ref` and
  the user's words.
- `deploy`: `shipped` with the deploy id. `none`: `shipped --ref none`.
