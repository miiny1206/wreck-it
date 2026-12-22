# API / backend (REST, GraphQL, jobs, DB changes)

## Variables and states

| Area | Variations |
|---|---|
| Input domain | missing field · null · wrong type · empty string · extra unknown field · unicode/emoji · very large payload · boundary numbers |
| Auth | no token · expired token · valid token of **another user/tenant** (IDOR) · lower role · revoked key |
| Idempotency | same request twice (client retry, double submit) · retry after a timeout where the first call actually succeeded |
| Concurrency | two writers on the same record · read-modify-write race · lockVersion / optimistic locking conflicts |
| Pagination & lists | empty · exactly one page · page boundary · item inserted/deleted between page requests |
| Time | timezone of server vs client vs DB · DST · end of month · expiry exactly at "now" |
| Dependencies | downstream timeout · 5xx · 429 · slow · returns stale or partial data |
| Data | existing old rows created before the change (nullable new column, old enum values) · migration rerun · rollback |
| Jobs / queues | job runs twice · runs out of order · fails halfway (partial writes) · retry after partial failure |
| Versioning | old clients (old app versions in the wild) calling the new API |

## Drivers and oracles

- Driving: `curl`/`httpie` with explicit headers; GraphQL via `curl` POST.
- Oracles: the response body and the resulting DB state (query it), service logs (`kubectl logs`, your log
  store), metrics and errors in your APM (New Relic, Datadog, Sentry...).
- For every write endpoint, check the side effects, not just the status code.
- Automated: write the checks as tests in the service's own suite, or an HTTP test project
  (Playwright `request` fixture, Vitest + fetch) when the service has none; same stability
  pass (`hunt.md` step 6b).

## Implicit oracles

No spec needed; check them on every request a test makes:

- No 5xx, and no unhandled exception or stack trace in the service log for the test's requests
  (correlate by request id).
- No stack, SQL or internal hostname in any error body.
- Every request answers within its timeout; no job left running or stuck in a queue.
- A 4xx carries a code and a message the client can act on; the same bad input gives the same
  4xx every time.
- Response shape matches the schema (P4) on success *and* on error.
- Query count per request doesn't grow with page size (N+1).
- Authz: another tenant's / role's id gives 403 / 404 with no payload (`security.md`).
