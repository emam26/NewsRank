# NewsRank

NewsRank is a small personalized news feed built around one measurable question: **does adding reader history improve the order of clicked stories over a popularity baseline?** It supports seven categories and a global or country-focused feed. Country selection is available for 30 countries; it uses country filters from GDELT, optional GNews, and FreeNewsApi.io, while RSS feeds are omitted because they have no standard country filter. Provider definitions differ, so country focus may include both local publishers and stories about that country. NewsRank links to publishers; none of these sources independently verifies story claims. If live sources are unavailable for a selected country, it shows no unfiltered sample stories.

## Architecture

```mermaid
flowchart LR
    UI[React + TypeScript reader and Studio] -->|profile, feed, typed events| API[FastAPI]
    API -->|cached metadata| NEWS[FreeNewsApi if configured + GDELT + optional RSS/GNews]
    NEWS -->|publisher title, URL, source and date| API
    API --> FEAT[src/newsrank/features.py]
    API --> DB[(SQLite by default; PostgreSQL when explicitly configured)]
    TSV[MIND-small TSV files] --> INGEST[Validate + versioned Parquet]
    INGEST --> REPLAY[Chronological impression replay]
    REPLAY --> FEAT
    FEAT --> RANK[Popularity / TF-IDF / LambdaRank]
    RANK --> REPORT[data/results/evaluation.json]
    REPORT --> API
```

Choose a category and a local demo profile to see the feed respond to that profile's interaction history. The API records each feed response and its ordered stories. The browser separately records a viewport exposure when at least half of a story card stays visible for one second; this still does not mean a story was read. Preview openings and publisher-link clicks are distinct actions. Seed interactions are identified separately. In the Reader, **No recorded exposure** filters out exact story IDs exposed in earlier snapshots for that local profile; **Previously in view** labels those stories. Clearing history clears this state. Provider link changes can create a new story ID, so the filter cannot always match the same report across changed URLs. This is a small content-based recommender, not a model trained on personal data. The LambdaRank model is for offline MIND evaluation and the original sample catalog only; it is not applied to live headlines. The native LightGBM model loads only when its local manifest, feature contract, and checksum validate. Live headlines use provider order or the deterministic content heuristic. **Headlines** follows provider ordering; it is not a NewsRank popularity measure. GNews headlines retain Google News ordering within that provider's results.

The Reader also has a separate **Search** page, manual saved searches, topic follows in **My library**, publisher/title-phrase mutes, and an optional category-spread control for For You. Search tries GDELT first, then configured GNews or FreeNewsApi.io if a provider errors or cannot support the selected filters; a valid empty result ends the search. Search results identify the provider, and stale cache entries are filtered to the requested time range. GNews may delay free-plan results; FreeNewsApi search matches titles only. Search text is sent in a POST body, is not persisted by the API, and may be sent to a configured fallback provider after an earlier provider errors. Saving a search or choosing **Review results** stores it in browser-local data. Mutes are applied by the API before ranking and impression logging. Category spread is a deterministic post-ranking adjustment; it does not change model scores or features. The **Potentially related coverage** hint uses title similarity, close timestamps, and distinct publisher domains within the current response page. Story preview can place those candidate headlines on a date-ordered timeline. Both are discovery aids, not proof of a shared event or corroboration. The **Evaluation & review** page in Model Studio lets you label Search relevance and related-story pairs; labels stay separate from ranking and API history, can be exported or deleted, and are not included in Reader JSON backup. Reader JSON backup contains browser-local stories, filters, preferences, follows, and saved searches; it excludes API history and credentials. The in-app evaluation reports only fully labeled top-ten Search queries and makes no recall claim for the bounded sample of unmatched pairs. See [MANUAL_FEATURE_EVALUATION.md](MANUAL_FEATURE_EVALUATION.md) for the judgment scale and reporting limits.

## Run the demo

Requires Python 3.10+ and Node.js 20.19+ (or 22.12+).

### API

From the repository root, in PowerShell. GDELT is used for headline discovery without an API key. The server caches results for an hour and keeps a shorter stale fallback. The reader loads headlines 20 at a time from a ranked, deduplicated snapshot; GDELT and RSS are queried once, while configured GNews pages are fetched as readers reach the end of each batch. Scrolling continues until the available sources run out. GNews pagination can reach its documented 1,000-article ceiling (100 pages at 10 articles/page); the provider's daily request quota still applies. This gives a long continuous feed, not an infinite supply of news. The snapshot expires after 30 minutes or an API restart, and the reader reports when current sources are caught up. **Refresh feed** starts a new snapshot and bypasses the fresh cache for the selected category; providers may return the same headlines, and cached results remain the fallback when sources fail. The current feed stays visible while a refresh is in progress. Each external request has a four-second timeout; FreeNewsApi.io detail requests are capped at three stories per category to limit serial waits and API use. Its docs currently state 5,000 requests/day and a two-requests/second limit; NewsRank discards article bodies after extracting headline metadata, links, and thumbnails. GNews is optional; its free plan is non-commercial, allows 100 requests/day and up to 10 articles/request, and delays articles by 12 hours. The **News from** selector defaults to Global. Country-focused feeds still request English-language headlines; GDELT filters publisher location, while GNews and FreeNewsApi may also return coverage about the selected country. Up to three HTTPS RSS URLs can be configured per category; RSS is not included in country-focused results. RSS descriptions and article bodies are discarded; a short GNews description may appear as a subtitle. Story cards show publisher-reported date/time in local time when available; GDELT's timestamp is labeled as first-seen. Publisher rights still apply to headlines and images, so use feeds according to their terms and review rights before public deployment. See the [GDELT DOC API](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/), [GNews pricing](https://gnews.io/pricing), the [GNews top-headlines API](https://docs.gnews.io/endpoints/top-headlines-endpoint), [FreeNewsApi.io docs](https://freenewsapi.io/docs/), and [FreeNewsApi.io terms](https://freenewsapi.io/terms.php).

```powershell
notepad .env
# Add optional provider keys in Notepad, replacing placeholders with your private keys:
# GNEWS_API_KEY=your-private-key
# FREENEWSAPI_KEY=your-private-key
# Optional: comma-separated HTTPS feed URLs, up to three for each category:
# NEWS_RSS_GENERAL=https://publisher.example/world/rss
# NEWS_RSS_WORLD=https://publisher.example/world/rss
# NEWS_RSS_BUSINESS=https://publisher.example/business/rss
# NEWS_RSS_TECHNOLOGY=https://publisher.example/technology/rss
# NEWS_RSS_SCIENCE=https://publisher.example/science/rss
# NEWS_RSS_HEALTH=https://publisher.example/health/rss
# NEWS_RSS_SPORTS=https://publisher.example/sports/rss
# NEWS_RSS_ENTERTAINMENT=https://publisher.example/entertainment/rss
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e .
uvicorn newsrank.api:app --reload --app-dir src --port 8001 --env-file .env
```

The NewsRank frontend has its own fixed port, `5175`; browser tests use `5176`. The API allows the NewsRank origin by default, so no extra CORS setting is needed. If you choose a different frontend port, set `$env:NEWSRANK_CORS_ORIGINS="http://127.0.0.1:<port>"` in the API PowerShell before starting Uvicorn.

Keep `.env` local; it is ignored by Git. The frontend never receives provider keys. SQLite is the default backend. To use PostgreSQL, set `NEWSRANK_DB_BACKEND=postgresql` and `NEWSRANK_DATABASE_URL` in the backend environment; migrations run at API startup, and `/api/ready` reports the selected backend. The frontend never receives the database URL. Cards show publisher images when a source supplies a secure image URL, and use NewsRank artwork as a fallback; all cards show publisher/date and link to the original story. NewsRank does not verify claims in linked stories. FreeNewsApi.io does not guarantee freshness or uptime, and its terms leave article and image rights with publishers; attribution is recommended and full-article republication is prohibited. Keep this a local demo and review provider and publisher terms before public deployment.

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the public NewsRank landing page at `http://127.0.0.1:5175`; select **Open Reader** or visit `http://127.0.0.1:5175/reader` directly. The landing page uses the approved V3 editorial design, loads no API or reader data, and contains no embedded Reader or Model Studio. The Reader continues to use its existing UI and styles. Static hosting must route `/reader` to the Vite SPA entry. Admin Studio authorization and public API separation remain release gates; the current local application is not approved for public exposure. Its Vite server uses this fixed port and exits with an error if the port is already occupied, instead of silently switching to another project's port. NewsRank's API uses `http://127.0.0.1:8001`, separate from the other local projects; `/docs` lists the API endpoints. Local SQLite interactions and request logs are written beneath `data/` and are git-ignored.

## Two-minute demo walkthrough

1. Open **For You**. To change the local demo profile, open **Reading preferences** and switch from **Technology reader** to **Sports reader**; profile selection is kept out of the feed header.
2. Open a publisher headline. NewsRank records a preview-open event tied to the feed impression. The preview offers a publisher link; following it records a separate publisher-click event. Neither event is treated as proof the article was read.
3. Switch to **New reader**. With no click history, it shows general headlines from the configured provider.
4. Choose **Trending** to see the current provider headlines. GNews's ordering comes from Google News rankings; this feed does not measure NewsRank reader-click popularity.
5. Scroll to **Model results**. It reports no evaluation until the local MIND pipeline creates measured results.

Technology and sports start with seeded sample interactions, not real user data. Clicks are local. Sample stories are original demo copy and are separate from live sources and MIND.

## MIND-small data and license

MIND-small is provided by Microsoft for non-commercial research use under its research license terms. The official site requires the user to read and accept the terms before downloading. **Accept those terms yourself before downloading**; this project does not accept them for you. The dataset authors describe `behaviors.tsv` as impression ID, anonymous user ID, timestamp, prior clicked-news history, and shuffled shown candidates with click labels. `news.tsv` contains article IDs, categories, titles, abstracts, URLs, and entity fields. The full article bodies are not included and the old URLs may have expired. See the [official MIND data description](https://github.com/msnews/msnews.github.io/blob/master/assets/doc/introduction.md) and [MIND paper](https://aclanthology.org/2020.acl-main.331/).

After downloading the official **MIND-small training and validation** ZIP files, put them anywhere local, then copy only the required TSVs into ignored local folders:

```powershell
python scripts/prepare_mind.py `
  --train-zip 'C:\path\to\MINDsmall_train.zip' `
  --validation-zip 'C:\path\to\MINDsmall_dev.zip' `
  --i-accepted-microsoft-research-terms
```

The explicit flag confirms that **you** accepted Microsoft's terms. The script copies `news.tsv` and `behaviors.tsv` only; it does not modify or commit the archives.

From WSL, run the same extraction script **inside the checkout where you will run training**. Windows Downloads are usually visible under `/mnt/c/Users/<your-Windows-user>/Downloads/`:

```bash
python scripts/prepare_mind.py \
  --train-zip '/mnt/c/Users/<your-Windows-user>/Downloads/MINDsmall_train.zip' \
  --validation-zip '/mnt/c/Users/<your-Windows-user>/Downloads/MINDsmall_dev.zip' \
  --i-accepted-microsoft-research-terms
```

This writes TSVs into that checkout's ignored `data/raw/` folders, so preparing the data in a separate Windows checkout will not populate the WSL checkout automatically.

In WSL, start from this checkout and install the small system dependencies used by Python virtual environments and LightGBM:

```bash
cd "/mnt/f/NewsRank — Personalized News Recommender"
python3 --version
sudo apt-get update
sudo apt-get install -y python3-venv libgomp1
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-ml.txt
python -m pip install -e .
```

If the ZIPs are already extracted in this checkout under `data/MINDsmall_train/` and `data/MINDsmall_dev/`, use the directory options instead:

```bash
python scripts/prepare_mind.py \
  --train-dir data/MINDsmall_train \
  --validation-dir data/MINDsmall_dev \
  --i-accepted-microsoft-research-terms
```

Both input modes require your own acceptance of Microsoft's terms. The script copies only `news.tsv` and `behaviors.tsv` into `data/raw/train/` and `data/raw/validation/`; it leaves the downloaded or extracted source files unchanged.

After you have personally read and accepted Microsoft's terms, prepare the local TSVs and run the complete model comparison:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-ml.txt
python -m pip install -e .
python scripts/prepare_mind.py --train-dir data/MINDsmall_train --validation-dir data/MINDsmall_dev --i-accepted-microsoft-research-terms
python scripts/run_model_comparison.py --validate-only --i-accepted-microsoft-research-terms
python scripts/run_model_comparison.py --i-accepted-microsoft-research-terms
```

`--validate-only` checks the prepared tables and writes processed Parquet files; it does not fit models. The last command runs the batch and saves progress after each learned model. `requirements-ml.txt` adds the CPU-only XGBoost package needed for this comparison without adding it to the web app's normal dependencies.

The batch compares seeded random order, 24-hour popularity, title similarity, the fixed hybrid heuristic, Logistic Regression, LightGBM Classifier, LightGBM LambdaRank, LightGBM RankXENDCG, and XGBoost LambdaMART. Neural models such as NRMS are deferred because they need a separate text-training pipeline. This tree and linear-model suite uses CPU; it has no training epochs. The tree rankers compare 60 and 120 boosting rounds using the internal validation split.

## Reproducible evaluation

### Expanded comparison in one WSL run

From the project directory and the existing WSL virtual environment, install the extra experiment packages and start the batch after accepting the MIND research terms:

```bash
python -m pip install -r requirements-experiments.txt &&
python scripts/run_expanded_comparison.py --i-accepted-microsoft-research-terms --device cuda
```

`--device cuda` checks for CUDA before loading the dataset. Use the [PyTorch installation selector](https://pytorch.org/get-started/locally/) to install a CUDA build that fits your WSL environment, or use `--device cpu`. Only MiniLM and NRMS use that device. The first MiniLM run downloads the pinned encoder and caches normalized headline embeddings in `data/processed/embeddings/`.

The batch includes the original nine methods, five additional tree models, four MiniLM configurations, NRMS, and eight feature ablations. It builds features once and saves each completed model with its train, validation, and test metrics under `data/results/model_comparison/<run-id>/`. Open `comparison.csv` to compare scores, `progress.json` to check status, and `report.json` for feature names, validation windows, history cohorts, and paired nDCG@10 bootstrap intervals. The two validation windows are chronological slices of the existing tuning partition. The test split uses the previously reviewed MIND-small dev archive for exploratory comparison.

NRMS runs for at most 20 epochs with patience of 5 on validation nDCG@10. The runner saves epoch metrics and the best validation checkpoint. Expanded runs keep their outputs in the run folder so they can be compared with the existing Model Studio report.

With those files under `data/raw/train/` and `data/raw/validation/`:

```powershell
python scripts/run_model_comparison.py --validate-only --i-accepted-microsoft-research-terms
python scripts/run_model_comparison.py --i-accepted-microsoft-research-terms
```

The pipeline validates timestamps, unique IDs, and candidate-to-news joins, then writes versioned Parquet tables to `data/processed/v1/`. It splits MIND-small train chronologically at an 80/20 boundary between distinct timestamps. The first 80% fits models; the later 20% selects tree rounds. All candidates in an impression and all impressions sharing a timestamp stay together. The original MIND-small dev archive is saved as the final `test` holdout; it is officially named `dev`, not a separate test download.

For every impression, popularity uses clicks from strictly earlier impressions within 24 hours. User history comes from the source's pre-impression `History` field. Offline text uses a fixed hashing vocabulary; IDF counts update only from articles in strictly earlier impressions, so future article text does not set the historical weights. Article availability in retrieval is a conservative proxy: an article must have appeared in a strictly earlier impression. Validation replay can use clicks from earlier validation impressions, as they would be observed before later requests in an online stream; model parameters stay frozen. Training and validation timestamps are checked for separation before replay.

The feature contract is versioned in `src/newsrank/features.py` and copied into the evaluation report. Offline and online paths use title-only input. Offline MIND replay uses fixed hashing and point-in-time IDF; online heuristic serving fits TF-IDF to the request catalog, so matching fields do not prove equal feature values. The serving health response validates artifacts, but the learned ranker remains disabled for live publisher headlines until encoder parity and separate live-domain qualification are measured.

Generated local files:

- `data/processed/v1/news.parquet` and behavior tables: validated, versioned data.
- `data/processed/v1/ranking_train.parquet`, `ranking_validation.parquet`, and `ranking_test.parquet`: one row per shown article, with impression ID, label, and the three historical features.
- `data/processed/v1/splits.json`: observed time boundaries and group counts.
- `data/results/model_comparison/<run-id>/`: timestamped run folder with `train_metrics.json`, `validation_metrics.json`, `test_metrics.json`, `comparison.csv`, `report.json`, `progress.json`, and saved fitted models. Metrics and progress update after each learned model finishes.
- `data/results/evaluation.json`: latest test-holdout metrics, read by the local Model Studio.
- `artifacts/ranker.txt`, `ranker_features.json`, and `ranker_manifest.json`: native LightGBM model, feature names, artifact checksum, feature contract, data hashes, split boundaries, and code commit.

Metrics are macro-averaged by impression. nDCG and MRR omit impressions with no clicks; AUC omits impressions without both click and non-click candidates, and reports its valid-impression count. **Interpretation:** ranking scores are conditional on articles that appeared in logged impressions and do not establish performance over the whole catalog or causal benefit in a live product. The MIND-small dev holdout is used once for comparison; choosing a winner after reviewing it makes that comparison exploratory. A separate untouched test set would be needed for a confirmatory model-selection claim.

The evaluation output is not committed by default. When you run it locally, the API reads it and the UI displays the actual measured MIND results. There are no placeholder benchmark scores.

To generate fresh MIND scores and fitted artifacts, run the setup and pipeline commands above from the WSL checkout after the licensed files are available. The original nine-model runner uses CPU. In the expanded runner, tree models use CPU while MiniLM and NRMS use the selected `--device` (`cuda` or `cpu`). A completed local run, `20261203T105455Z_c343c605`, is stored under ignored `data/results/model_comparison/`; it uses the previously reviewed MIND-small dev archive and remains exploratory, not confirmatory. Dataset, model, and report outputs stay under ignored local `data/` and `artifacts/` folders.

The API validates and loads the native ranker when first needed. Restart the API after a training run to let it discover the new artifact. It may rank original demo stories when the manifest and feature schema match; the learned model stays disabled for live headlines.

### Focused validation-only feature ablation (M2)

After accepting the research terms, use a clean committed checkout in the existing experiment environment:

```bash
python -m newsrank.ablation --i-accepted-microsoft-research-terms --device cuda
```

Use `--device cpu` when CUDA is unavailable. The study reads only `data/raw/train/`, reuses chronological replay and the original distinct-timestamp split, and fixes LambdaRank at 120 boosting rounds. It compares the original three features, eight-feature popularity extension, all 13 features, removal of the three expanded-history features, removal of both semantic features, removal of all six popularity features, and a six-feature popularity-only ranker without any personalized inputs. The original heuristic and recent-popularity baseline use the same validation impressions. Removing expanded history still retains base personalization and semantic similarity; the popularity-only model is the non-personalized control.

Outputs are isolated under ignored `data/results/feature_ablation/<run-id>/`: progress, report, comparison table, feature order, provenance, input hashes, chronological windows, history cohorts and paired user-clustered intervals. Batch prediction time excludes encoding and is not online latency. The already inspected development validation data are exploratory; the official dev archive is not read. No model is exported to serving, no existing experiment report is overwritten, and the live learned-ranker gate remains closed.

## Serving and load measurement

The API writes one local JSONL record per request to `data/results/requests.jsonl` and exposes recent in-process p50/p95 latency at `/api/metrics`. Run the load check while the API is running:

```powershell
python scripts/load_test.py --requests 200 --concurrency 10
```

It reports client-side p50/p95 latency, request rate, and error rate to the terminal and `data/results/load_test.json`. These are measurements from that run on that machine, not a production capacity claim. The endpoint accepts `--requests` and `--concurrency` to adjust the run.

Observed local run: **200 requests**, concurrency **10**, client-side p50 **15.85 ms**, p95 **34.06 ms**, **540.05 requests/s**, error rate **0%**. This is one run against the local Windows development server.

### Synthetic runtime and local collection

For a reproducible synthetic runtime check of the heuristic, shared feature computation, serving imports, model availability, warm API latency, cold startup, and peak process memory, run from PowerShell:

    python scripts/benchmark_runtime.py

The check makes no provider requests, does not read MIND files, and writes a new report under ignored data/results/runtime_benchmark/<run-id>/. It measures the sample catalog, not production traffic. See docs/DEPLOYMENT_READINESS.md for configuration and deployment limits.

The bounded GDELT collector supports the API's configured SQLite or PostgreSQL database. It can be run manually:

    python -m newsrank.collect_headlines --category general --category world

It stores allowlisted headline metadata, keeps at most ten results per category, applies a seven-day retention window, and labels entries fresh, stale, or empty. Set `NEWSRANK_COLLECTION_INTERVAL_SECONDS` to a positive integer to enable the API lifespan scheduler; the default `0` leaves it disabled. Collection runs immediately at startup, then waits that interval after each bounded run. A process lock and database lease prevent overlap, and provider calls do not hold database transactions open. The API uses the cache only as a labeled global-feed fallback when live sources return no headlines. Country-focused feeds never use the unfiltered cache. GET /api/collection-status reports cache freshness and the scheduler state. See [deployment readiness](docs/DEPLOYMENT_READINESS.md) for production requirements and verified limits.

## Candidate retrieval comparison (M3)

After accepting the research terms, run from a clean committed checkout in the existing experiment environment:

```bash
python -m newsrank.retrieval_comparison --i-accepted-microsoft-research-terms --device cuda
```

CPU is also supported. This reads only the MIND-small training archive, reuses chronological replay and the distinct-timestamp 80/20 development split, and evaluates up to 1,000 evenly spaced validation impressions. It compares the unchanged 75-popularity/25-lexical reference with five budget-matched methods: popularity, lexical, MiniLM semantic, 75/25 popularity/lexical, and 50/25/25 popularity/lexical/semantic. Each matched method returns up to 100 unique previously observed articles, filling the budget when available; missing usable history falls back to popularity.

Reports under ignored `data/results/retrieval_comparison/<run-id>/` distinguish eligible-item micro and macro recall from recall over all logged clicked items, show the availability ceiling and actual candidate counts, and include history cohorts and paired user-clustered intervals for macro recall. Timings describe shared offline retrieval and embedding preparation, not online latency. The development partition is already inspected; the official dev archive is not read, no learned model is retrained, and no retrieval policy is enabled for live headlines.

## API

- `GET /api/health`
- `GET /api/ready` reports database and schema readiness; `GET /api/collection-status` reports collector freshness.
- `GET /api/research-evidence` returns validated aggregate metrics from the selected local experiment reports.
- `GET /api/profiles`
- `GET /api/feed?profile_id=technology&tab=for-you&limit=10`
- `GET /api/feed?profile_id=new&tab=for-you&limit=10`
- `POST /api/search` with JSON `query`, `profile_id`, optional `country`, `timespan` (`24h` or `7d`), and optional `refresh`; query text is not persisted. It returns only provider results and never falls back to sample stories.
- Feed responses include `has_more` and an opaque `next_cursor`; pass the cursor back as `cursor=...` to load the next page from the same ranked snapshot. GNews can supply pages through its provider limit. Refreshing starts a new snapshot.
- Optional `country=BD` selects a country-focused feed (global is the default); supported codes are listed in the Reader selector. RSS is skipped for country filters because it cannot be filtered consistently.
- Optional feed query parameters `preferred_topics=technology,sports` and `hidden_ids=id1,id2`; add `&refresh=true` to bypass the current provider cache.
- Feed options `muted_publishers` and `muted_title_phrases` accept repeated values; `category_spread` is `focused` (default), `balanced`, or `broad`. Reuse the same values with a cursor; changing filters requires starting a new snapshot.
- `POST /api/events` with `event_id`, `impression_id` from the feed/search response, `profile_id`, `article_id`, and `event_type` (`preview_open`, `publisher_click`, `save`, `unsave`, `hide`, or `unhide`). Save/hide signals are stored separately, idempotently, and do not enter recommender history or ranking.
- `POST /api/exposures` with `event_id`, `impression_id`, `profile_id`, and `article_id`; records a card exposure after the browser’s visibility threshold.
- `GET /api/history?profile_id=technology` returns that local profile’s sanitized interaction history. `DELETE /api/history?profile_id=technology` clears its local actions and viewport exposure records; cleared demo seeds are not regenerated on restart.
- `POST /api/articles/{article_id}/click` with `{"profile_id":"technology"}` remains as a legacy preview-history route; new clients should use typed events.
- `GET /api/results`
- `GET /api/metrics`
- `GET /api/source-health`, `/api/engagement`, and `/api/load-test`

Saved stories, hidden stories, preferences, follows, and saved searches are stored in browser local storage for this demo; they are not authenticated or synced between devices. JSON export/import supports merge or replace for the selected profile and has a 1 MiB size cap; server-side interaction and feedback history are excluded. Hidden story IDs, publisher mutes, and title-phrase mutes are sent to the local feed API and omitted before a new impression is logged. In **For You**, selected topic preferences add a small `0.3` heuristic score boost to matching categories; this explicit preference is not part of the trained feature contract or MIND evaluation. Category spread runs after ranking and leaves scores unchanged. The Headlines tab keeps provider ordering. Exposure, save, and hide records do not affect ranking.

The API exposes `POST /api/exposures` for one idempotent viewport exposure per story and impression, `GET /api/engagement` for the For You/Headlines served → exposed → previewed → publisher-clicked funnel, position breakdown, save/hide action counts, and separate per-surface Search totals. Search impressions are not included in recommendation-feed metrics. These are local descriptive signals, not readership proof or recommendation-quality metrics. Provider checks are process-local and clear when the API restarts; errors store only their type. `GET /api/load-test` reads the ignored local `data/results/load_test.json` report and returns “not run” when it is absent.

## Verify changes

```powershell
python -m pytest
Push-Location frontend
npm run build
npm run test:e2e
Pop-Location
```

The browser test uses stubbed API responses and Playwright Chromium. Install its browser once with `cd frontend; npx playwright install chromium`. The tests cover API event validation, source failure metadata, feed preference behavior, feature calculations and Reader/Studio navigation plus viewport exposure. A MIND score or load result should be reported only after the corresponding pipeline or load command has actually run. These UI and tracking changes do not require model training.

The public-demo session browser check is skipped in the default local-mode suite. To run it explicitly in PowerShell:

    $env:VITE_PUBLIC_DEMO_MODE = "true"
    npm run test:e2e -- tests/e2e/public-demo-review.spec.ts
