# NewsRank deployment readiness

Status as of 2026-12-04: local demonstration is ready; public deployment remains blocked.

## Implemented

- Serving and research dependencies are split. requirements-serving.txt omits PyTorch, Sentence Transformers, CatBoost, XGBoost, LightGBM, pandas, PyArrow, and MIND-processing packages. The API import check succeeds with those optional research libraries blocked. Scikit-learn may attempt an optional pandas import, which fails safely when pandas is absent.
- SQLite schema migrations are versioned through version 2. GET /api/ready checks the database connection and schema.
- Explicit public-demo mode creates signed anonymous sessions, uses an HttpOnly cookie, binds a guest profile server-side, expires sessions, and rejects cross-session history and event access. Normal local mode still uses sample profiles.
- Production CORS requires exact HTTPS origins. Public API responses are private/no-store, and request bodies are limited to 64 KiB during incremental reads.
- The Dockerfile runs as a non-root user. compose.yaml is local-only, binds the API to loopback, keeps data in a named volume, sets CPU/memory/process limits, and checks /api/ready.
- python -m newsrank.collect_headlines can collect bounded GDELT metadata into the shared local SQLite database. No scheduler is configured.
- python scripts/benchmark_runtime.py saves a unique report under ignored data/results/runtime_benchmark/.

## Deployment blockers

1. PostgreSQL is not implemented or verified. API queries and schema creation still depend on SQLite behavior. Versioned SQLite migrations do not make the application PostgreSQL-compatible. No cloud or multi-instance deployment is safe on the current persistence layer.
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
| NEWSRANK_DB_PATH | SQLite file path for the current local implementation. Persistent storage is required to keep sessions across restarts. |
| NEWSRANK_METRICS_PATH | Optional JSONL request-metrics path; defaults under ignored data/results/. |
| VITE_PUBLIC_DEMO_MODE | Build-time frontend switch; set true when the API uses public-demo mode. |
| VITE_API_URL | API origin for the frontend. An empty value uses same-origin /api and requires a reverse proxy. |

Provider keys remain backend-only in ignored .env; never put them in frontend build variables. A deployment target and final host settings have not been selected because PostgreSQL support is missing. Recheck official current hosting and provider terms after the persistence decision is resolved.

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

## PostgreSQL storage foundation (integration pending)

`src/newsrank/storage.py` defines the explicit SQLite/PostgreSQL transaction
interface and `src/newsrank/postgres_migrations.py` defines a fresh PostgreSQL
schema corresponding to SQLite v2. Timestamp strings and integer flags remain
compatible with the existing schema. The connection cap is process-local
(eight PostgreSQL connections), not a pool. These modules do **not** yet replace
the API or collector's SQLite connections. Public deployment remains blocked.

Install the optional dependency in the project virtual environment:
`python -m pip install -r requirements-postgres.txt`. The new interface accepts
`NEWSRANK_DB_BACKEND=postgresql` and `NEWSRANK_DATABASE_URL` together; it rejects
missing or inconsistent backend configuration. Never put the URL in Git or logs.

For the new isolated integration tests, set `NEWSRANK_TEST_POSTGRES_URL` in the
local shell to the dedicated loopback PostgreSQL test database (database name
starting with `newsrank_test`), then run
`python -m pytest tests/test_storage.py -q`. The tests create and remove only
their own unique synthetic schemas. Without that environment variable the real
PostgreSQL cases skip. The Reader API, collector, concurrency and security suites
must still be ported and verified against both backends.
