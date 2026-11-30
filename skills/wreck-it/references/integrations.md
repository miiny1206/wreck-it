# Third-party integrations (analytics, CRM, commerce, payments, push, loyalty)

The defining rule: **the external system is the oracle.** "The SDK call ran" or "the
request returned 200" proves nothing. Check the effect on the other side: the event in
the dashboard, the discount on the order, the profile property, the push delivered.
A mocked SDK in a unit test is even weaker: it checks the call we meant to make, not
the request the SDK actually sends. Look at the real request (on an intercepting proxy) and the
real effect on their side.

**Prove the oracle can fail.** Before trusting "the event arrived", make it not arrive
or arrive wrong (drop the argument, use an identity they reject, block their host) and
confirm the oracle shows it. A dashboard that looks the same either way verifies
nothing.

## Questions for every integration point

1. **How will I see the result from their side?** Dashboard, their API, webhook log,
   debug/live view. Find it before testing; without it you can't test the integration.
2. **Which account/environment am I hitting?** Test vs prod keys, the right store/brand,
   the right list/segment. A wrong-account bug looks exactly like "nothing happened".
3. **How is the user identified?** email · external id · anonymous id · device token.
   What happens on guest → login (merge?), logout, account switch, missing email?
4. **What does it do on bad input?** Many integrations **silently drop** unknown keys,
   wrong attribute names, unlisted identities. Assume silent failure and verify.
5. **How many times did it happen?** Exactly once. Check for duplicates across
   re-init, resume, retry, re-login.

## Failure modes to vary

| Mode | Try |
|---|---|
| Down / timeout / 5xx / 429 | block the host on the proxy, map-local a 429/500, throttle; does the app still work and recover? |
| Slow | does a late response overwrite newer state? does UI hang? |
| Duplicate delivery | retries, double init, webhook redelivery |
| Out of order | events arriving in a different order than sent |
| Stale data | cached config/segments/prices after they changed on their side |
| Version / schema | API version pinned vs what the account expects (e.g. a pinned storefront API version); deprecated fields |
| Identity mismatch | profile created twice (anonymous + identified), properties on the wrong profile |
| Partial success | multi-step flow where step 2 fails after step 1 succeeded |
| Config off | integration disabled for this brand/flag: no calls, no errors, no leftover UI |

## Analytics/event checklist

For each event: fires **exactly once** per real action · correct name · correct
properties (types, currency, ids) · attached to the correct profile · fires in every
entry path (cold start, resume, push, deep link) · does not fire when it shouldn't
(background refresh, re-render, re-init).
