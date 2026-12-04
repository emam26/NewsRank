# NewsRank deployment readiness

Status as of 2026-12-04: local demonstration is ready; public deployment remains blocked.

## PostgreSQL integration setup

The API and collector use the shared SQLite/PostgreSQL storage interface. PostgreSQL migrations run at API startup; the collector uses the same explicit backend configuration. PostgreSQL changes remain subject to the checks and limitations listed below.

Install serving dependencies with `python -m pip install -r requirements-serving.txt`, then install the package with `python -m pip install -e .`. Psycopg 3 is included. Configure both `NEWSRANK_DB_BACKEND=postgresql` and `NEWSRANK_DATABASE_URL` through the environment or a local ignored .env file. Never expose database credentials in frontend variables. With the default `NEWSRANK_DB_BACKEND=sqlite`, the application uses `NEWSRANK_DB_PATH`; inconsistent or invalid PostgreSQL configuration fails closed.

The API startup applies ordered migrations before serving requests. Check `/api/ready` after startup for the backend and schema version. Use only synthetic data for integration tests.

For an isolated local Compose check, choose a synthetic password and set `NEWSRANK_TEST_DB_PASSWORD`, and set `NEWSRANK_DATABASE_URL` to a PostgreSQL URL using host `db`, port 5432, user and database `newsrank_test`, and that password. URL-encode reserved password characters. Then run:

    docker compose -f compose.yaml -f compose.postgres.yaml config
    docker compose -f compose.yaml -f compose.postgres.yaml up --build
    docker compose -f compose.yaml -f compose.postgres.yaml ps

The override creates a separate named PostgreSQL volume and binds its host port to loopback. Stop with `docker compose -f compose.yaml -f compose.postgres.yaml down` to retain the synthetic data; removing the volume deletes it.

Before a real upgrade, create and verify an independent PostgreSQL backup using the provider's supported backup mechanism or `pg_dump`. Review migration compatibility before rollout. Roll back the application image and restore the verified backup into a separate database if schema rollback is required. Never restore over the only copy or assume an older application can read a newer schema. Cloud backup and rollback have not been tested here.

## Implemented

- Serving and research dependencies are split. requirements-serving.txt omits PyTorch, Sentence Transformers, CatBoost, XGBoost, LightGBM, pandas, PyArrow, and MIND-processing packages. The API import check succeeds with those optional research libraries blocked. Scikit-learn may attempt an optional pandas import, which fails safely when pandas is absent.
- SQLite and PostgreSQL schema migrations are versioned through version 3. GET /api/ready checks the configured database connection and reports its backend and schema version.
- Explicit public-demo mode creates signed anonymous sessions, uses an HttpOnly cookie, binds a guest profile server-side, expires sessions, and rejects cross-session history and event access. Normal local mode still uses sample profiles.
- Production CORS requires exact HTTPS origins. Public API responses are private/no-store, and request bodies are limited to 64 KiB during incremental reads.
- The Dockerfile runs as a non-root user. compose.yaml is local-only, binds the API to loopback, keeps data in a named volume, sets CPU/memory/process limits, and checks /api/ready.
- python -m newsrank.collect_headlines can collect bounded GDELT metadata into the configured SQLite or PostgreSQL database. No scheduler is configured.
- python scripts/benchmark_runtime.py saves a unique report under ignored data/results/runtime_benchmark/.

## Deployment blockers

1. PostgreSQL now runs the API and collector in isolated synthetic integration tests, but production load, cloud networking, managed backups, connection-pool sizing and recovery have not been verified. No public or multi-instance deployment is enabled by this change.
2. No container smoke test was possible because Docker/Compose is unavailable. The Compose healthcheck and Dockerfile are not runtime-verified.
3. Collection is manual. The command is bounded and reusable by a future scheduler, but no scheduler is installed or connected.
4. Live learned ranking is disabled. The local full-model artifact failed validation/loading during the runtime check, and no trusted compatible eight-feature artifact was found. The feed continues to use the deterministic heuristic or provider order.
5. The bounded shadow-diagnostic helper is not wired to a runner or persistent collector. The API reports disabled/unavailable because no compatible ranker or live feature state is qualified. No feature-distribution comparison was produced, and shadow scores or agreement are not evidence of recommendation quality.
6. The blinded human-review workflow is browser-local and reviews one active feed. It does not compare two rankers; labels require real reader judgments.

## Configuration reference

Keep values in ignored local .env or the deployment platform's secret settings. Never commit a populated .env or paste a session secret into a public issue.

| Variable | Purpose |
| --- | --- |
| NEWSRANK_ENV | Use production to enable strict production CORS and cookie checks. |
| NEWSRANK_PUBLIC_DEMO | Set true only for isolated anonymous public-reader mode. |
| NEWSRANK_SESSION_SECRET | Random secret of at least 32 bytes. Generate it locally; do not reuse a provider key. |
| NEWSRANK_SESSION_TTL_SECONDS | Session lifetime; the API clamps it to 300 seconds through 7 days. |
| NEWSRANK_COOKIE_SECURE | Must be true for production or cross-site cookies. |
| NEWSRANK_COOKIE_SAMESITE | Use lax for same-site hosting; use none plus Secure when frontend and API are cross-site. |
| NEWSRANK_CORS_ORIGINS | Comma-separated exact HTTPS frontend origins in production; wildcards are rejected. |
| NEWSRANK_DB_BACKEND | Select `sqlite` (default) or `postgresql`; PostgreSQL requires NEWSRANK_DATABASE_URL and never falls back to SQLite. |
| NEWSRANK_DATABASE_URL | PostgreSQL connection URL. Keep it server-side and out of source control. |
| NEWSRANK_DB_PATH | SQLite file path; ignored when NEWSRANK_DB_BACKEND=postgresql. SQLite needs persistent storage to keep sessions across restarts. |
| NEWSRANK_METRICS_PATH | Optional JSONL request-metrics path; defaults under ignored data/results/. |
| VITE_PUBLIC_DEMO_MODE | Build-time frontend switch; set true when the API uses public-demo mode. |
| VITE_API_URL | API origin for the frontend. An empty value uses same-origin /api and requires a reverse proxy. |

Provider keys remain backend-only in ignored .env; never put them in frontend build variables. A deployment target and final host settings have not been selected. Recheck official current hosting and provider terms before public deployment.

## Local checks and rollback

Run the API locally, then check GET /api/health and GET /api/ready. The Compose file is intended for local packaging checks:

    docker compose config
    docker compose up --build
    docker compose ps
    docker compose logs --tail=100 api

Stop local containers while retaining their data volume:

    docker compose down

For a code rollback, restore the last reviewed source revision and rebuild the API image. Keep the named data volume unless the owner explicitly wants to erase it. Do not use docker compose down -v as a routine rollback.

These Docker commands were not executed because Docker/Compose is unavailable. This local Compose file is not a cloud deployment recipe.

## PostgreSQL integration status

`src/newsrank/storage.py` provides the explicit SQLite/PostgreSQL transaction
interface. API startup runs ordered PostgreSQL migrations, and collector reads,
upserts, status writes and retention use the same configured backend. Schema
version 3 adds a unique event-ID registry so concurrent retries and cross-kind
ID reuse are handled atomically. PostgreSQL connections are limited to eight
per process; this is a cap, not a connection pool, so deployment worker counts
must be budgeted accordingly. PostgreSQL migrations initialize schema and demo
profiles only; they do not copy or read local SQLite histories. SQLite write
transactions acquire the writer slot at the start, while collector provider
requests remain outside all database transactions.

Run the SQLite backend suite with `python -m pytest -q`. To execute real
PostgreSQL checks, set `NEWSRANK_TEST_POSTGRES_URL` to a loopback test database
whose name starts with `newsrank_test`, then run
`python -m pytest tests/test_storage.py tests/test_postgres_api_collector.py -q`.
The integration tests create and remove unique `newsrank_test_*` schemas only.
Without that variable, the real PostgreSQL tests skip. The isolated synthetic
PostgreSQL tests were run in WSL against the local PostgreSQL 16 test container
on 2026-12-04. `python -m pytest -q` completed with 144 passed, including SQLite
and PostgreSQL API, collector, concurrency, session-isolation, deletion and
persistence checks. Public deployment is still blocked by the unverified
container/cloud setup and the independent product blockers listed above.
