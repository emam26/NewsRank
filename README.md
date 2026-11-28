# NewsRank

NewsRank is a small news feed demo built around one measurable question: **does adding reader history improve the order of clicked stories over recent popularity?** The UI uses a short catalog of original sample stories and three clearly labeled demo readers. Offline model evidence comes only from a real, local MIND-small evaluation; no benchmark scores are checked in or shown before a run.

## Architecture

```mermaid
flowchart LR
    UI[React + TypeScript feed] -->|profile, tab, clicks| API[FastAPI]
    API --> FEAT[src/newsrank/features.py]
    API --> DB[(Local SQLite clicks)]
    TSV[MIND-small TSV files] --> INGEST[Validate + versioned Parquet]
    INGEST --> REPLAY[Chronological impression replay]
    REPLAY --> FEAT
    FEAT --> RANK[Popularity / TF-IDF / LambdaRank]
    RANK --> REPORT[data/results/evaluation.json]
    REPORT --> API
```

The same three candidate features are used in evaluation and serving: 24-hour click popularity, TF-IDF similarity to the reader's clicked articles, and the reader's share of clicks in the candidate's category. The feed retrieves from the small demo catalog, then uses a trained LambdaRank model when `artifacts/ranker.joblib` exists. Before training, personalized profiles use a deterministic feature-weighted fallback; an empty history uses popularity.

## Run the demo

Requires Python 3.10+ and Node.js 20.19+ (or 22.12+).

### API

From the repository root, in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e .
uvicorn newsrank.api:app --reload --app-dir src
```

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the local URL Vite prints (normally `http://127.0.0.1:5173`). The API is at `http://127.0.0.1:8000`; `/docs` lists its endpoints. Local SQLite interactions and request logs are written beneath `data/` and are git-ignored.

## Two-minute demo walkthrough

1. Open **For You** as **Technology reader** and note the technology-heavy lead story.
2. Switch to **Sports reader**. Its seeded sample history should produce a visibly different feed.
3. Open a story; the click is saved locally and the feed refreshes behind the article panel.
4. Switch to **New reader**. With no history, the API returns the popularity order.
5. Choose **Trending** to see the shared popularity feed, then scroll to **Model results**. It clearly says the evaluation has not run until the local MIND pipeline creates measured output.

The technology and sports histories are seeded demo interactions, not real user data. The sample articles are original demo copy and are separate from MIND.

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

To run the model pipeline from WSL, use the same checkout and Python commands:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install -e .
python scripts/run_pipeline.py --validate-only
python scripts/run_pipeline.py
```

The LambdaRank model uses LightGBM's CPU implementation by default. MIND-small does not require GPU training; the available GPU is not used by this simple ranker.

## Reproducible evaluation

With those files under `data/raw/train/` and `data/raw/validation/`:

```powershell
python scripts/run_pipeline.py --validate-only
python scripts/run_pipeline.py
```

The pipeline validates timestamps, unique IDs, and candidate-to-news joins, then writes versioned Parquet tables to `data/processed/v1/`. It splits the labeled training archive chronologically at an 80/20 boundary between distinct timestamps. All candidates from an impression and every impression sharing a timestamp remain together. The later training portion selects 60 vs. 120 LambdaRank trees; the official labeled MIND-small validation archive is used as the final holdout after settings are frozen.

For every impression, popularity uses clicks from strictly earlier impressions within 24 hours. User history comes from the source's pre-impression `History` field. Text uses a fixed hashing vocabulary; IDF counts update only from articles in strictly earlier impressions, so future article text does not set the historical weights. Article availability in retrieval is a conservative proxy: an article must have appeared in a strictly earlier impression. Validation replay can use clicks from earlier validation impressions, as they would be observed before later requests in an online stream; model parameters stay frozen. Training and validation timestamps are checked for separation before replay.

Generated local files:

- `data/processed/v1/news.parquet` and behavior tables: validated, versioned data.
- `data/processed/v1/ranking_train.parquet` and `ranking_validation.parquet`: one row per shown article, with impression ID, label, and the three historical features.
- `data/processed/v1/splits.json`: observed time boundaries and group counts.
- `data/results/evaluation.json`: measured nDCG@10, MRR, deltas vs. popularity, cold-start simulations, unseen-article results, and sampled Recall@100 plus eligibility.
- `artifacts/ranker.joblib`, `ranker.txt`, and `ranker_features.json`: fitted model and feature names.

**Interpretation:** ranking scores are conditional on articles that appeared in logged impressions. They do not establish performance over the whole catalog or causal benefit in a live product. Clicks are implicit feedback. Zero-history results are labeled simulations. Retrieval Recall@100 uses up to 1,000 evenly spaced validation impressions and reports the eligible-click fraction separately. Short-history and unseen-clicked-item slices are descriptive subsets; check their impression counts before interpreting them.

The evaluation output is not committed by default. When you run it locally, the API reads it and the UI displays the actual measured MIND results. There are no placeholder benchmark scores.

**Training is required** to generate the MIND score table and the fitted LambdaRank artifact. The pipeline trains LightGBM on CPU by default; MIND-small is modest enough for this simpler setup. It is WSL-friendly, but you need not configure GPU LightGBM. Run the setup and pipeline commands above from the WSL checkout after the licensed files are available. The files and outputs remain local and git-ignored.

The API loads the ranker when it starts. Restart the API after a training run to switch the live demo from its feature-weighted fallback to the fitted LambdaRank model.

## Serving and load measurement

The API writes one local JSONL record per request to `data/results/requests.jsonl` and exposes recent in-process p50/p95 latency at `/api/metrics`. Run the load check while the API is running:

```powershell
python scripts/load_test.py --requests 200 --concurrency 10
```

It reports client-side p50/p95 latency, request rate, and error rate to the terminal and `data/results/load_test.json`. These are measurements from that run on that machine, not a production capacity claim. The endpoint accepts `--requests` and `--concurrency` to adjust the run.

Observed local run: **200 requests**, concurrency **10**, client-side p50 **15.85 ms**, p95 **34.06 ms**, **540.05 requests/s**, error rate **0%**. This is one run against the local Windows development server.

## API

- `GET /api/health`
- `GET /api/profiles`
- `GET /api/feed?profile_id=technology&tab=for-you&limit=10`
- `GET /api/feed?profile_id=new&tab=for-you&limit=10`
- `POST /api/articles/{article_id}/click` with `{"profile_id":"technology"}`
- `GET /api/results`
- `GET /api/metrics`

## Verify changes

```powershell
python -m pytest
cd frontend; npm run build
```

The tests cover feature behavior and ranking metric edge cases. A MIND score or load result should be reported only after the corresponding pipeline or load command has actually run.
