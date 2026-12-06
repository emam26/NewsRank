# NewsRank deployment readiness

Status as of 2026-12-04: the local release candidate passed backend, frontend, browser, and isolated Docker/PostgreSQL verification. Public deployment was not performed and is not approved by this work.

## Production requirements

When `NEWSRANK_ENV=production`, startup requires all of the following:

- `NEWSRANK_PUBLIC_DEMO=true` so each anonymous reader gets a server-bound, isolated session.
- `NEWSRANK_DB_BACKEND=postgresql` and a valid `NEWSRANK_DATABASE_URL`; there is no SQLite fallback.
- A session secret of at least 32 bytes, `NEWSRANK_COOKIE_SECURE=true`, and exact HTTPS entries in `NEWSRANK_CORS_ORIGINS`.
- A persistent PostgreSQL database and a stable session secret across API restarts.

Readiness requires every expected migration through schema version 7. Version 7 adds password credentials and preserves existing account identities and sessions. Version 6 adds opt-in reader account identities and OAuth sessions; the prior schema-5 smoke and restore records below remain historical evidence, not schema-6 verification. PostgreSQL migrations add profile cascades and collection leases. Existing orphaned reader records stop the upgrade with an error and are preserved for review; migration does not silently remove them.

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

- Backend: the full suite passed **160 tests** against SQLite and a fresh isolated PostgreSQL 16 database named `newsrank_test_regression` on loopback port 32775. Coverage includes migrations, event idempotency, concurrency, session expiry, authorization, profile cleanup, collector overlap, stale cache and persistence. The previously used PostgreSQL test container and its database were not touched.
- Frontend: `npm run build` passed (`tsc -b` and Vite production build).
- Playwright: the standard suite passed **25 tests** with two mode-gated tests skipped; the public-demo review and real PostgreSQL Reader smoke passed separately (**27 distinct browser tests exercised**). The live PostgreSQL browser flow covered desktop and phone layouts, session cookies, preview events, history deletion, a second isolated session, and the honest missing-local-report state. Deterministic UI-only fixtures cover rendering and sorting research tables.
- Docker: both Compose configurations validated; the API image was built and ran as user `newsrank` (UID 10001). `/api/ready` reported PostgreSQL schema 5; live learned ranking remained disabled. The serving image contained NumPy, scikit-learn, and Psycopg and omitted PyTorch, Sentence Transformers, LightGBM, XGBoost, and pandas. `scripts/ci/container_smoke.py` passed against the isolated API and verified a reader session, event history, and history persistence across an API restart.
- Persistence: a PostgreSQL-backed session, preview event, and stale collector record survived an API container restart. The deterministic collector workflow returned `ok` and `/api/collection-status` reported `stale`. A separate live GDELT collection attempt returned `unavailable` while the API stayed healthy; tests verify provider failure preserves prior successful cache data.
- Hardening: production configuration, Secure cookie policy, endpoint authorization, 64 KiB body limit, request/session rate limits, bounded log rotation, schema mismatch, migration gaps, and orphan-preserving upgrade failure have regression tests.

The ignored local measurement report is `data/results/release_candidate/rc_20261204_verification/measurements_final.json`. In a bounded 40-request, concurrency-4 warm cached-feed burst against the isolated PostgreSQL API, p50 was **56.553 ms**, p95 **74.985 ms**, throughput **64.34 requests/s**, and observed errors **0/40**. This is burst behavior under a per-IP 120/minute fixed-window limit, not sustained production capacity. API process RSS was about **159 MiB** after warm-up; restarting both the PostgreSQL and API containers and waiting for API readiness took **8.079 seconds**. PostgreSQL process RSS was about **28 MiB** idle. Current Docker cgroup readings after the run were 104.6 MiB for API and 20.1 MiB for PostgreSQL. The local Compose limits were 1 GiB/2 CPU per service.

## Final pre-deployment gate (2026-12-04)

### Synthetic PostgreSQL backup and restore

- Created a custom-format `pg_dump` from the isolated `newsrank_test` database, restored it into a separate `newsrank_restore_test` database, and started a second API container against that restored database.
- Restored API readiness reported PostgreSQL schema version **5/5**. The original signed reader cookie resolved to the same profile after restoration; one history entry was present before and after.
- Restored counts were **5 migrations, 2 sessions, 2 impressions, 2 events, 1 collected headline and 1 collection-status row**. The dump was **22,763 bytes**, SHA-256 `09474301134e0564c556f336198c8240fb47e3b97937fe7df33b65b78b06f7c9`.
- The synthetic-only archive is retained locally at `data/results/release_candidate/gate_20261204_predeploy/synthetic-postgres.dump`. It is ignored by Git. No existing reader database or research result was used or overwritten.

### Live news source and degraded mode

- The GDELT request from WSL failed with an `URLError` caused by a TLS handshake timeout after **4.33 seconds**, approximately the configured four-second request timeout. This confirms an egress/provider-path failure in this environment, not that GDELT is globally offline.
- Through the existing RSS adapter, the official NASA Breaking News feed returned **10 current headline records in 639.9 ms**. NASA publishes RSS feeds for reuse in reader applications; educational/informational presentation must credit NASA, avoid implied endorsement, and respect any item-level third-party rights. The feed was tested through the adapter but is not installed as a default NewsRank source. See [NASA RSS feeds](https://www.nasa.gov/rss-feeds/) and [NASA media guidance](https://www.nasa.gov/nasa-brand-center/images-and-media/).
- In the PostgreSQL-backed API, GDELT appeared as `error`, `/api/ready` remained healthy, and the feed returned HTTP 200 with `source_mode=unavailable` and the message “Live news sources are unavailable; showing the original sample stories.” That fallback is explicit sample content, not represented as current news. Existing tests verify stale-cache preservation when a previous successful collection exists.
- The current [FreeNewsApi.io terms](https://www.freenewsapi.io/terms.php) allow research, monitoring, dashboards and similar lawful use, but quotas may change, availability is not guaranteed, publisher rights remain with the publishers, and full-article redistribution is prohibited. Public display should retain publisher attribution and link to the original. The [GNews Free plan](https://gnews.io/pricing) is restricted to non-commercial use, so it is not a safe source for a commercial launch.

### Ten-minute bounded workload

The ignored report and RSS memory samples are `data/results/release_candidate/gate_20261204_predeploy/long_workload.json` and `long_workload_memory.csv`.

| Measure | Observed |
| --- | ---: |
| Duration / requests | 599.5 seconds / 600 |
| Request rate | 60.05 per minute |
| HTTP errors | 0 / 600 |
| Feed mode | `unavailable` for all 600; disclosed sample fallback |
| Latency p50 / p95 | 49.906 / 53.242 ms |
| Latency p99 / maximum | 4,356.277 / 4,389.142 ms |
| API RSS | 160,816–165,192 KiB (mean 164,471 KiB) |
| PostgreSQL RSS | 28,272 KiB |
| PostgreSQL database size | 8,477,719 → 8,977,431 bytes (**+499,712 bytes**) |
| API restart to readiness | 2.114 seconds |

The p99/max tail comes from GDELT retrying after its 4-second timeout; the API reports fallback mode rather than failing the request. Warm traffic remained fast, but this periodic provider retry is a release blocker for an experience that promises fresh headlines. Target-host egress and a live source must be checked before public launch. This synthetic workload does not establish a traffic capacity or a long-term storage-growth forecast.

### Best-effort $0 hosting plan

This is a design proposal only; no accounts, services, domains, or cloud databases were provisioned.

| Layer | Candidate | Current free-tier facts and fit |
| --- | --- | --- |
| Static frontend and same-origin API path | Cloudflare Pages (`*.pages.dev`) with a Pages Function for `/api/*` | Static asset requests are unlimited; Pages Function requests use the Workers Free allowance of **100,000/day** and **10 ms CPU per request**. Pages Functions must bypass static asset routes. |
| FastAPI API | Render Free web service (`*.onrender.com`) behind the Pages Function | **0.1 CPU / 512 MB RAM**, sleeps after 15 idle minutes and may take about a minute to wake; local filesystem is ephemeral; 750 workspace free-instance hours/month. Fine for a low-traffic demo, weak availability and latency for a public service. |
| PostgreSQL | Neon Free | **1 GB/project**, **100 CU-hours/month**, autoscaling up to 2 CU, and a 6-hour instant-restore window. App should use the pooled `-pooler` endpoint; use a direct endpoint for migrations and `pg_dump`/`pg_restore`. Neon requires TLS. |

These limits are from the providers’ current official [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/), [Pages Functions pricing](https://developers.cloudflare.com/pages/functions/pricing/), [Render free service limits](https://render.com/docs/free), [Render compute plans](https://render.com/docs/compute-plans), and [Neon Free plan update](https://neon.com/blog/neon-free-plan-1-gb-per-project). Render’s free Postgres is rejected for this plan because it expires after 30 days and has no backups. Neon’s six-hour restore window is not an independent backup; keep verified off-provider `pg_dump` backups and rehearse restores.

### Trusted proxy, limits, TLS and cookies

The proposed Pages Function proxy gives the browser one HTTPS origin for the UI and `/api`, allowing the existing `HttpOnly; Secure; SameSite=Lax` cookie without third-party-cookie dependence. The Function must forward the API’s domainless `Set-Cookie` header unchanged. Its origin request to Render must also be HTTPS; Neon connections use TLS.

The API currently rate-limits `request.client.host`, which will be the shared proxy address behind a Pages Function. Do **not** turn on Uvicorn’s wildcard proxy trust or accept raw `X-Forwarded-For`, `X-Real-IP`, or client-supplied `CF-Connecting-IP`. Before launch, the edge Function should delete all inbound identity/signature headers, read the Cloudflare-provided client address only on the incoming edge request, apply per-IP limits to anonymous session creation and burst limits, then attach an HMAC-signed client identity containing timestamp, method and path. The API must verify that signature and age, reject unsigned proxy traffic in production, and use only the verified identity in its existing per-IP limiter. Keep the HMAC secret in Cloudflare and Render secret stores; never send it to the browser. Verify direct-origin requests and spoofed-header attempts are rejected.

Cloudflare’s Worker Rate Limiting binding is approximate and **per Cloudflare location**, not a strict global quota. Cloudflare Free WAF allows one IP-keyed rule with a 10-second period. Use the Worker binding for path-specific limits and the WAF rule as an outer burst guard; keep the API’s verified-client limit as the origin safeguard. The shared proxy scheme is not implemented or staging-tested yet, so public mode remains blocked until the HMAC contract and limits have regression coverage.

### CI additions

The PostgreSQL-only workflow has been extended to run the full backend suite against synthetic PostgreSQL, a frontend production build, standard and public-reader Playwright suites, and an isolated PostgreSQL container smoke including a reader session/history restart check and desktop/phone Reader browser flow. Model Studio table rendering uses deterministic UI-only test fixtures; the container smoke separately checks the honest missing-local-report state. All corresponding local checks passed; GitHub Actions status remains pending until these changes are pushed.

## Release blockers

- GDELT TLS egress fails in WSL, and the deployed-host network has not been checked. The only successful live source verified here was the NASA RSS adapter; it is not a broad replacement feed and is not configured by default.
- The Pages-to-Render signed-proxy contract is design only; app rate limiting currently sees a shared proxy address. Do not expose the API through that proxy until HMAC verification and origin bypass tests are implemented.
- The zero-cost host plan is best-effort, not a reliability promise: Render Free sleeps and has limited CPU; Neon Free has compute/storage caps and a short restore window. Public-service availability and independent backup automation are not verified.
- Cloud hosting, DNS, credentials, source publishing policy, and public deployment have not been set up. Learned live ranking remains disabled.

## Earlier sizing note

The earlier 512 MiB per-service estimate came from the short warm-feed burst and is superseded by the ten-minute synthetic measurements above. The longer run used local Compose limits of 1 GiB and 2 CPUs per service; it does not prove how the API behaves on Render Free at 0.1 CPU. Keep the learned ranker disabled and treat the HMAC proxy integration, target-host provider access, backup operations, and staging browser/TLS checks as release blockers.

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
