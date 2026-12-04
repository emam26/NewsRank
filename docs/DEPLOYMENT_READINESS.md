# NewsRank deployment readiness

Status as of 2026-12-04: the local release candidate passed backend, frontend, browser, and isolated Docker/PostgreSQL verification. Public deployment was not performed and is not approved by this work.

## Production requirements

When `NEWSRANK_ENV=production`, startup requires all of the following:

- `NEWSRANK_PUBLIC_DEMO=true` so each anonymous reader gets a server-bound, isolated session.
- `NEWSRANK_DB_BACKEND=postgresql` and a valid `NEWSRANK_DATABASE_URL`; there is no SQLite fallback.
- A session secret of at least 32 bytes, `NEWSRANK_COOKIE_SECURE=true`, and exact HTTPS entries in `NEWSRANK_CORS_ORIGINS`.
- A persistent PostgreSQL database and a stable session secret across API restarts.

Readiness requires every expected migration through schema version 5. PostgreSQL migrations add profile cascades and collection leases. Existing orphaned reader records stop the upgrade with an error and are preserved for review; migration does not silently remove them.

The API caps request bodies at 64 KiB, public requests at 120/minute per observed client IP, and new sessions at 10/minute per observed IP. Rate-limit state is process-local and uses a fixed window. Behind a reverse proxy, requests can share the proxy address; use an edge rate limit and a correctly trusted client-IP configuration before a public launch. Uvicorn limits concurrent requests to 32. PostgreSQL connections are capped at eight per process. Request JSONL logs omit query strings, cookies, and bodies and rotate at 10 MiB with one previous file retained.

## Bounded news collection

`NEWSRANK_COLLECTION_INTERVAL_SECONDS` defaults to `0` (disabled). A positive value starts a local API lifespan task; it collects the eight configured categories immediately, then waits the configured interval after each run. Each run keeps at most ten allowlisted metadata records per category and applies seven-day retention. Provider requests run without a database transaction open. A process lock and a PostgreSQL/SQLite lease prevent overlap. Provider errors mark the attempt unavailable while preserving the prior successful timestamp and cached rows, so the cache can be reported as stale.

Do not enable this setting on a public host until the operator has chosen the collection cadence and source limits. The Compose smoke configuration leaves it disabled. No public cloud scheduler was activated.

## Local Docker verification

The API image and both Compose configurations were verified with WSL Docker. Use a unique Compose project name and a synthetic password for another isolated run. Set the database URL password to the same value as `NEWSRANK_TEST_DB_PASSWORD`, and set a random local `NEWSRANK_SESSION_SECRET`:

```powershell
$env:NEWSRANK_API_PORT = '18001'
$env:NEWSRANK_TEST_DB_PASSWORD = '<synthetic-local-password>'
$env:NEWSRANK_DATABASE_URL = 'postgresql://newsrank_test:<url-encoded-password>@db:5432/newsrank_test'
$env:NEWSRANK_SESSION_SECRET = '<random-secret-at-least-32-bytes>'
$env:NEWSRANK_COLLECTION_INTERVAL_SECONDS = '0'
docker compose -p newsrank-rc -f compose.yaml -f compose.postgres.yaml config
```

The PostgreSQL override creates a project-scoped volume, publishes the database on a random loopback port, and defaults to local public-reader mode. The API is loopback-bound and uses a parameterized host port. Both test services have 1 GiB memory, 2 CPU, and 128-process limits. For local HTTP only, the override uses a non-Secure cookie; production must use HTTPS and Secure cookies.

Start with `docker compose -p newsrank-rc -f compose.yaml -f compose.postgres.yaml up --build -d`; check `/api/health`, `/api/ready`, and `/api/collection-status`; stop only that project with `docker compose -p newsrank-rc -f compose.yaml -f compose.postgres.yaml down`. Do not add `-v` when keeping its synthetic database. These are local integration settings, not a cloud deployment recipe.

## Verification evidence

- Backend: `NEWSRANK_TEST_POSTGRES_URL` pointed to a loopback PostgreSQL 16 test database named `newsrank_test`; `python -m pytest -q` passed **160 tests**, including SQLite and real PostgreSQL migrations, event idempotency, concurrent feed/event/history operations, session expiry, authorization, profile cleanup, collector overlap, stale cache and persistence.
- Frontend: `npm run build` passed (`tsc -b` and Vite production build).
- Playwright: the default suite passed 25 tests; its two mode-gated tests were then run separately and passed (public-demo review and real PostgreSQL Reader smoke). Thus all 27 browser tests were exercised. The actual Reader smoke covered desktop and phone layouts, session cookies, preview event persistence, history deletion, a second isolated session, and Model Studio evidence tables.
- Docker: both Compose configurations validated; the API image built and ran as user `newsrank`. `/api/ready` reported PostgreSQL schema 5; live learned ranking remained disabled. Serving image inspection found NumPy, scikit-learn, and Psycopg; it did not include PyTorch, Sentence Transformers, LightGBM, XGBoost, or pandas.
- Persistence: a PostgreSQL-backed session, preview event, and stale collector record survived an API container restart. The deterministic collector workflow returned `ok` and `/api/collection-status` reported `stale`. A separate live GDELT collection attempt returned `unavailable` while the API stayed healthy; tests verify provider failure preserves prior successful cache data.
- Hardening: production configuration, Secure cookie policy, endpoint authorization, 64 KiB body limit, request/session rate limits, bounded log rotation, schema mismatch, migration gaps, and orphan-preserving upgrade failure have regression tests.

The ignored local measurement report is `data/results/release_candidate/rc_20261204_verification/measurements_final.json`. In a bounded 40-request, concurrency-4 warm cached-feed burst against the isolated PostgreSQL API, p50 was **56.553 ms**, p95 **74.985 ms**, throughput **64.34 requests/s**, and observed errors **0/40**. This is burst behavior under a per-IP 120/minute fixed-window limit, not sustained production capacity. API process RSS was about **159 MiB** after warm-up; restarting both the PostgreSQL and API containers and waiting for API readiness took **8.079 seconds**. PostgreSQL process RSS was about **28 MiB** idle. Current Docker cgroup readings after the run were 104.6 MiB for API and 20.1 MiB for PostgreSQL. The local Compose limits were 1 GiB/2 CPU per service. No meaningful production storage-growth or long-duration capacity test was performed.

## Initial resource estimate and remaining limits

For a best-effort single-instance deployment, plan one API process and one PostgreSQL service. The smoke test suggests starting with at least 512 MiB for the API and 512 MiB for PostgreSQL, with one shared CPU each if the host permits; the local test used 1 GiB and 2 CPUs each. This is an initial sizing hypothesis from a small synthetic workload, not a capacity guarantee. Verify the chosen provider's current free-tier limits, persistent-disk allowance, sleep behavior, connection limits, and backup options before selecting a host.

Public rollout still needs a hosting target, trusted proxy/rate-limit design, persistent-backup and restore rehearsal, longer-duration load and database-growth measurements, and collection/provider operational decisions. Learned live ranking remains disabled. The interactive browser session test used local HTTP only; production TLS, hosting, and public access were not tested.

## Environment reference

| Variable | Purpose |
| --- | --- |
| `NEWSRANK_ENV` | Set to `production` to enforce public-mode, PostgreSQL, HTTPS CORS, and cookie requirements. |
| `NEWSRANK_PUBLIC_DEMO` | Enable isolated anonymous reader sessions. Required in production. |
| `NEWSRANK_SESSION_SECRET` | Random secret, at least 32 bytes; keep server-side and stable across restarts. |
| `NEWSRANK_SESSION_TTL_SECONDS` | Session lifetime, clamped to 300 seconds through 7 days. |
| `NEWSRANK_COOKIE_SECURE` / `NEWSRANK_COOKIE_SAMESITE` | Production requires Secure. Use `lax` for same-site; `none` requires Secure. |
| `NEWSRANK_CORS_ORIGINS` | Exact frontend origins; production requires HTTPS and rejects wildcards. |
| `NEWSRANK_DB_BACKEND` / `NEWSRANK_DATABASE_URL` | Select PostgreSQL explicitly; never expose the URL to Vite. |
| `NEWSRANK_DB_PATH` | SQLite path for local mode; ignored for PostgreSQL. |
| `NEWSRANK_COLLECTION_INTERVAL_SECONDS` | `0` disables scheduling; a positive integer enables the bounded API-lifespan collector. |
| `NEWSRANK_METRICS_PATH` | Optional bounded request JSONL path under ignored local data by default. |
| `NEWSRANK_API_PORT` | Local Compose host port; defaults to 8001 and binds to loopback. |
| `VITE_PUBLIC_DEMO_MODE` / `VITE_API_URL` | Frontend public-session mode and backend origin. |

Never commit populated `.env` files, database URLs, cookies, session secrets, provider keys, MIND data, or generated research results. For a real upgrade, back up the database independently and verify the backup before applying migrations. Preserve the last known-good database during rollback.
