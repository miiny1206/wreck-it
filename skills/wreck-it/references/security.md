# Security: trust boundaries, every target

Every target has someone who shouldn't see or change something, and some input it renders
back. Test both on purpose. Scope: our own systems on a test or staging environment or a local build, with test
accounts we own. Never production data, never another customer's account, never a load that
could harm a shared environment. Anything beyond that (a full pentest, a third party's system)
needs written approval from whoever owns it; propose it, don't run it.

## Model it

- **Actors**: guest, each role (viewer, editor, admin, owner, support / impersonation), a user of
  another tenant / app / merchant, an expired or revoked session, a direct API caller with no UI.
- **Resources × actions**: every noun in scope × read / create / update / delete / publish /
  export. The authz matrix is actors × resources × actions; each cell is `allow` or `deny` from
  the spec (ask when it isn't written), checked on the server's answer, not on the hidden button.
- **Rendered input**: every field a user or merchant can type into that is shown again anywhere
  (preview, another user's screen, an e-mail, a push, the mobile app, a PDF / CSV export).
- **Secrets**: tokens, API keys, signing keys, the session itself: where they are stored, sent,
  logged and cached.

## Variations

| Area | Variations |
|---|---|
| Authz | each cell of the matrix through the UI *and* by calling the API directly; another tenant's id in the URL / body (IDOR); a lower role replaying a higher role's request; a hidden or disabled action called anyway; mass assignment (an extra `role` / `ownerId` / `price` field in the body) |
| Session | expired mid-flow; logout in one tab, act in another; token reused after logout or password change; two accounts in the same browser / device in sequence (nothing from A left for B); refresh-token rotation and replay |
| Injection | the corpus below in every rendered field, URL param, file name, rich-text and HTML / markdown field, CSV / spreadsheet export (`=HYPERLINK(...)`), search box, header that's echoed back |
| Redirects and links | `returnUrl` / `redirect` / `next` params set to another origin, `//evil.example`, `javascript:`; user-entered link fields rendered as `href` |
| Uploads | wrong extension vs real type, SVG with script, huge file, zero bytes, path in the file name (`../`), same name twice |
| Secrets exposure | secrets in the JS bundle or source maps, in `localStorage`, in URLs (logged by proxies and analytics), in error reports / crash logs / analytics events, in a response a lower role can read |
| Abuse | the same request 100× (rate limit, lockout), enumeration (does "user not found" differ from "wrong password"?), very large page sizes |
| Cookies and headers (web) | `Secure`, `HttpOnly`, `SameSite` on session cookies; CSRF on cookie-authenticated writes; CSP present and not `unsafe-inline` everywhere; CORS not reflecting any origin with credentials |
| Mobile | deep link to a screen that needs login or another role; tokens in secure storage, not AsyncStorage / plain prefs; cleartext traffic; data visible in the app switcher snapshot |
| Dependencies | `bun audit` / `npm audit` / osv-scanner on the lockfile; advisories for the versions the diff bumps (research step) |

## Injection corpus

Use as fuzz seeds (P1) and as data-attack values. Each one sets a canary instead of doing harm:

```
<img src=x onerror="window.__xss=1">
"><svg onload="window.__xss=1">
javascript:window.__xss=1
<a href="javascript:window.__xss=1">x</a>
{{7*7}}  ${7*7}  <%= 7*7 %>
' OR '1'='1    "; --
../../../../etc/passwd
=HYPERLINK("https://example.invalid","x")
\uFEFF \u200B \u202E  (BOM, zero-width space, right-to-left override; insert the real characters)
```

## Oracles and mutations

| Invariant | Oracle | Mutation that must turn it red |
|---|---|---|
| Never data across a role or tenant | the server's answer for the denied cell is 403 / 404 with no payload; the UI shows no data either | remove the server-side check (keep the UI hiding the button): the direct API call now returns data |
| User content never executes | `window.__xss` stays undefined after every page that renders the field; no dialog fired (`page.on('dialog')`); `{{7*7}}` never renders as `49` | render the field unsanitised (e.g. `dangerouslySetInnerHTML` without the sanitiser): the canary fires |
| No open redirect | after login with a foreign `returnUrl`, the final URL's origin is ours | drop the origin check |
| No secret leaves where it belongs | grep the built bundle, source maps, HAR, logs and analytics payloads for the token / key values | log the token on purpose: the grep finds it |
| Session ends when it says | the old token gets 401 after logout / password change | skip the server-side revoke |

A finding here is a `B#` with severity by impact (data of another tenant > own data > nothing
reachable), a repro test, and redacted evidence: no real tokens in tickets, HARs or screenshots.
