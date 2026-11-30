# Web (browser apps, admin portals, SPA and SSR)

## Variables and states

| Area | Variations |
|---|---|
| Navigation | direct URL / bookmark into a deep page · refresh mid-flow · back/forward (bfcache) · open in new tab · URL params edited by hand · a route that doesn't exist |
| Multi-tab | same user in two tabs: edit in one, act in the other; logout in one; two users editing the same record |
| Session | expired session mid-form (is the input lost?) · login redirect returns to the right page · cookies/storage blocked or cleared · storage full |
| Forms | double submit · Enter vs click · browser autofill · paste · validation on blur vs submit · unsaved-changes guard · save fails (5xx, offline): is the form kept? |
| Rendering | SSR vs client navigation (hydration mismatch) · slow network skeleton/loading · empty and error states · error boundary per section (one failing widget must not blank the page) |
| Deploys | a tab open on the old build after a deploy: lazy chunk 404 on next navigation, stale cached `index.html`, old client calling a changed API |
| Viewport | mobile · tablet · desktop · zoom 200% · very wide screens |
| Browsers | Chrome · Safari (date inputs, storage, cookies, ITP differ most) · Firefox |
| Locale & time | other language, long translations breaking layout · RTL · timezone of browser vs server · DST |
| Access | keyboard only (tab order, focus trap in modals, focus returned on close) · screen reader names · reduced motion |
| Roles | each role/permission level; a lower role hitting a higher role's URL directly (`security.md`) |

## Drivers

- **Automated tests**: the repo's Playwright project (find `playwright.config.*` or `e2e/`), or
  whatever e2e runner the repo already has. Write every integration check there.
- **Exploring and checking by hand**: a browser your agent can drive (a browser MCP server, the
  Chrome DevTools MCP server, Playwright's codegen): snapshot for refs, then act; read network,
  console, vitals, a performance trace, a heap snapshot.
- A finding from exploring counts once a repro test in the Playwright project fails on it.

## Implicit oracles: one fixture, every test

Attach these to every page in the suite so every test checks them without saying so:

```ts
// fixtures/watch.ts: fail the test on any of these; the allowlist is reviewed
page.on('pageerror', e => errors.push(`pageerror: ${e.message}`));
page.on('console', m => m.type() === 'error' && !ALLOWED.some(r => r.test(m.text())) && errors.push(m.text()));
page.on('requestfailed', r => errors.push(`failed: ${r.url()} ${r.failure()?.errorText}`));
page.on('response', r => r.status() >= 500 && errors.push(`${r.status()} ${r.url()}`));
page.on('request', r => counts.set(key(r), (counts.get(key(r)) ?? 0) + 1));   // loop / duplicate oracle
// afterEach: expect(errors).toEqual([]); no key(r) above its expected count
```

- Hydration warnings (React "did not match", "hydration failed") count as errors.
- A spinner or skeleton still visible after its timeout is a stuck state, like a crash.
- `ALLOWED` lists known noise with a reason and a ticket each; it only shrinks.
- Mutation for the fixture itself: throw in a click handler, fire a request twice; the test
  must go red on each.

## Other oracles

- Network: status codes, duplicate requests, payloads (HAR for any network-related bug; redact
  tokens before attaching to a ticket).
- The system the page writes to: reload and read back, the API, the database, the mobile app
  that renders what the portal saved.
- Server / edge logs for the requests the test made.
- Accessibility: `@axe-core/playwright` on every screen the suite visits; serious / critical
  fail the test, existing ones go to a list with tickets.
- Visual: `toHaveScreenshot()` (procedures.md P5).
- Performance: Web Vitals and bundle budgets (`performance.md`).
