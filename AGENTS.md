# NewsRank project memory

## Project goal

Build a small, interview-ready news recommender. The demo feed uses original sample stories and local demo profiles. Offline model evidence comes only from a real MIND-small run; never fill missing results with examples or expected numbers.

## Architecture and decisions

- Python package: `src/newsrank`; FastAPI serves the demo and reads local SQLite state.
- Reader impressions and ordered article metadata are stored in SQLite; typed, idempotent `preview_open` and `publisher_click` events must reference the same profile's impression. Seed and legacy preview history remain identified separately. Opening a preview is not evidence that a story was read.
- Feed stories include `previously_exposed`, computed from exact article IDs with an exposure timestamp before that feed snapshot began. The Reader labels these “Previously in view” and filters “No recorded exposure”; viewport exposure is not reading, and clearing local profile history clears these exposure records. Provider URL changes can change story IDs.
- `GET /api/history` returns sanitized per-profile interaction history; `DELETE /api/history` clears it without reseeding. Reader saves, hidden stories, and preference choices stay in browser local storage and are local-demo state, not authenticated account data. Topic chips are notes only and do not change ranking; category buttons filter the active feed.
- LightGBM artifacts use native text serialization plus a manifest; serving verifies the manifest, feature names/version, and SHA-256 before loading. Health reflects actual validation. The learned ranker stays disabled on live publisher headlines; provider order or the deterministic heuristic is used.
- Offline MIND and demo serving now share title-only text input, but their encoders and IDF scopes differ and feature parity is not qualified. Keep the live learned-ranker gate closed until feature values are validated on the live domain.
- React + TypeScript client: `frontend/`.
- Local development uses NewsRank frontend `127.0.0.1:5175`, browser-test frontend `127.0.0.1:5176`, and API `127.0.0.1:8001`. The user's Tandem app currently uses port 5174; keep NewsRank separate and align Vite config, Playwright config, API CORS, and README.
- Shared candidate features live in `src/newsrank/features.py` and are used by offline ranking and serving.
- MIND files, SQLite state, trained models, and generated results stay under ignored `data/` or `artifacts/` paths.
- MIND data requires the user's acceptance of Microsoft's research license terms. Do not accept those terms on the user's behalf.
- GDELT provides no-key live discovery; configured FreeNewsApi.io, optional GNews, and category RSS feeds augment it. Global news is the default. Country focus accepts the codes in `news_source.COUNTRIES`, queries GDELT/GNews/FreeNewsApi with their country filters, and omits unfilterable RSS. Country semantics differ: GDELT filters publisher location; GNews and FreeNewsApi may include stories about the selected country. English is still the requested language. Keep provider keys and up to three HTTPS RSS URLs per category in ignored local `.env`; never expose keys to the frontend. Store/display only titles, publisher/date, thumbnails, and original links from RSS/GDELT/FreeNewsApi; do not display or persist FreeNewsApi article bodies. Show attribution, don't claim independent fact-checking, and don't imply metadata/image URLs grant republication rights. If country-filtered live sources fail, do not show unfiltered sample stories.
- Ordinary feed reads use the one-hour provider cache. Reader Refresh sends `refresh=true` to bypass a fresh cache; source errors still fall back to cached headlines when available, so a successful refresh can legitimately return no new stories.
- The Reader loads up to 20 stories per page with automatic scroll continuation. A ranked feed snapshot is held in API memory for 30 minutes and each page gets its own impression ID; provider ranking does not shift as reader history changes. Once the current source set is exhausted, configured GNews can supply additional pages up to its documented 1,000-article limit. This is continuous scrolling through available provider results, not a literally unlimited news supply. API restarts expire snapshots; tell the reader to refresh. Keep the current feed visible during manual refresh. Provider timestamps are shown in local time; label GDELT's `seendate` as first-seen, not publication time.
- Use short provider descriptions as story subtitles only when available; continue discarding RSS descriptions and FreeNewsApi article bodies. Hide generic provider-order/demo prompts, and keep specific reader-history explanations.
- Keep profile selection in Reading preferences, not the reader header. Keep profile stats, the feed-level explainer, and the Model Studio promo out of the reader sidebar; story-level reasons and source disclosure remain, and Model Studio stays reachable from navigation.
- Show publisher/source/date and link to the original article. Do not claim provider-sourced stories are independently fact-checked. MIND results are offline ranking evidence, not live-feed validation.
- Keep `.env.example` files out of Git; the local frontend example is intentionally untracked.
- Prefer small, direct implementations. Add a dependency or abstraction only when it supports a required capability.
- Follow the supplied reader and Model Studio mockup structure. Keep live source state, story-level reasons, offline evaluation, and serving evidence tied to API responses. GNews descriptions may appear as short subtitles; do not show RSS descriptions or FreeNewsApi article bodies.

## Reuse before reading

Read this file first, then use `README.md` for setup and pipeline commands. Search the relevant source before opening whole files. Keep durable project facts here; keep detailed method and setup docs in README and link to them rather than copying them into this file.

For larger independent tasks, use `.agents/skills/orchestrated-engineering/SKILL.md`. For context reuse and documentation work, use `.agents/skills/token-efficient-project-work/SKILL.md`.

## Validation

The README lists the current setup and verification commands. Latest validation: `python -m pytest -q` passed 42 tests; `npm run build` succeeded; Playwright passed 9 browser tests, including prior-exposure filtering, manual pagination when no unexposed stories remain, cursor scrolling, impression-bound story actions, scrolling past a fully hidden first page, and country selection. `git diff --check` was clean before the final documentation update. A previous live local API check returned 10 unique stories on each of the first two pages with distinct impression IDs and `has_more=true`. No MIND data, measured evaluation report, or trained artifact was present in this checkout; the user must accept the research terms and provide the dataset before running the offline pipeline. Record only commands actually run and their observed outcome.
