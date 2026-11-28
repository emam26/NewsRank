from __future__ import annotations

import json
import os
import sqlite3
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .recommender import load_catalog, rank_articles
from .news_source import API_KEY, FREENEWSAPI_KEY, fetch_headlines

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("NEWSRANK_DB_PATH", ROOT / "data" / "newsrank.db"))
RESULTS_PATH = Path(os.getenv("NEWSRANK_RESULTS_PATH", ROOT / "data" / "results" / "evaluation.json"))
METRICS_PATH = ROOT / "data" / "results" / "requests.jsonl"
ARTICLES = load_catalog()
article_by_id = {article["id"]: article for article in ARTICLES}
live_article_by_id: dict[str, tuple[float, dict]] = {}
article_cache_lock = Lock()
ARTICLE_CACHE_SECONDS = 2 * 60 * 60
MAX_CACHED_ARTICLES = 30
latencies = deque(maxlen=2000)
metrics_lock = Lock()

@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_db()
    yield


app = FastAPI(title="NewsRank API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def _remember_live_articles(articles: list[dict]) -> None:
    now = time.monotonic()
    with article_cache_lock:
        for article_id, (saved_at, _) in list(live_article_by_id.items()):
            if now - saved_at >= ARTICLE_CACHE_SECONDS:
                del live_article_by_id[article_id]
        for article in articles:
            live_article_by_id[article["id"]] = (now, article)
        while len(live_article_by_id) > MAX_CACHED_ARTICLES:
            oldest = min(live_article_by_id, key=lambda key: live_article_by_id[key][0])
            del live_article_by_id[oldest]


def _live_article(article_id: str) -> dict | None:
    with article_cache_lock:
        cached = live_article_by_id.get(article_id)
        if not cached:
            return None
        saved_at, article = cached
        if time.monotonic() - saved_at >= ARTICLE_CACHE_SECONDS:
            del live_article_by_id[article_id]
            return None
        return article


def initialize_db() -> None:
    with connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS clicks (id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, clicked_at TEXT NOT NULL, article_data TEXT)")
        click_columns = {row[1] for row in db.execute("PRAGMA table_info(clicks)")}
        if "article_data" not in click_columns:
            db.execute("ALTER TABLE clicks ADD COLUMN article_data TEXT")
        profiles = [
            ("technology", "Technology reader", "Starts with technology headlines; clicks shape the feed"),
            ("sports", "Sports reader", "Starts with sports headlines; clicks shape the feed"),
            ("new", "New reader", "Starts with general headlines and no click history"),
        ]
        db.executemany("INSERT OR IGNORE INTO profiles VALUES (?, ?, ?)", profiles)
        db.executemany("UPDATE profiles SET description=? WHERE id=?", [(item[2], item[0]) for item in profiles])
        seeded = db.execute("SELECT COUNT(*) FROM clicks WHERE profile_id IN ('technology','sports')").fetchone()[0]
        if not seeded:
            now = datetime.now(timezone.utc).isoformat()
            db.executemany("INSERT INTO clicks(profile_id, article_id, clicked_at) VALUES (?, ?, ?)", [
                ("technology", item, now) for item in ("tech-01", "tech-02", "tech-03")
            ] + [
                ("sports", item, now) for item in ("sports-01", "sports-02", "sports-03")
            ])


@app.middleware("http")
async def record_request(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
        return response
    finally:
        elapsed = (time.perf_counter() - started) * 1000
        with metrics_lock:
            latencies.append(elapsed)
        METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with METRICS_PATH.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"time": datetime.now(timezone.utc).isoformat(), "path": request.url.path, "latency_ms": round(elapsed, 3)}) + "\n")


class ClickRequest(BaseModel):
    profile_id: str


@app.get("/api/health")
def health():
    return {"status": "ok", "model_loaded": (ROOT / "artifacts" / "ranker.joblib").exists()}


@app.get("/api/profiles")
def profiles():
    with connect() as db:
        rows = db.execute("SELECT p.id, p.name, p.description, COUNT(c.id) AS history_count FROM profiles p LEFT JOIN clicks c ON c.profile_id=p.id GROUP BY p.id ORDER BY CASE p.id WHEN 'technology' THEN 1 WHEN 'sports' THEN 2 ELSE 3 END").fetchall()
    return [dict(row) for row in rows]


@app.get("/api/feed")
def feed(profile_id: str = "technology", tab: str = Query("for-you", pattern="^(for-you|trending)$"), limit: int = Query(10, ge=1, le=20)):
    with connect() as db:
        profile = db.execute("SELECT id FROM profiles WHERE id=?", (profile_id,)).fetchone()
        if profile is None:
            raise HTTPException(status_code=404, detail="Profile not found")
        rows = db.execute("SELECT article_id, article_data FROM clicks WHERE profile_id=? ORDER BY id DESC LIMIT 100", (profile_id,)).fetchall()

    category = "general" if tab == "trending" or profile_id == "new" else profile_id
    candidates, state = fetch_headlines(category)
    if candidates:
        source_mode = "live_cached" if state == "stale" else "live"
        provider = candidates[0].get("provider_name", "News provider")
        if tab == "trending" and provider == "GNews":
            source_message = "GNews top headlines use Google News rankings; they are not NewsRank reader-click popularity."
        elif tab == "trending":
            source_message = f"{provider} headlines from multiple publishers. This view is not ranked by NewsRank reader clicks."
        else:
            source_message = f"{provider} {category} headlines from multiple publishers. Clicks update this local profile's ranking."
        if source_mode == "live_cached":
            source_message = f"{provider} is temporarily unavailable; showing the last cached publisher headlines."
    else:
        candidates = ARTICLES
        source_mode = "demo" if state == "demo" else "unavailable"
        if state == "unavailable":
            if FREENEWSAPI_KEY and not API_KEY:
                source_message = "FreeNewsApi.io is unavailable; showing the original sample stories."
            elif FREENEWSAPI_KEY and API_KEY:
                source_message = "GNews and FreeNewsApi.io are unavailable; showing the original sample stories."
            else:
                source_message = "GNews is unavailable; showing the original sample stories."
        else:
            source_message = "Showing original sample stories. Add GNEWS_API_KEY or FREENEWSAPI_KEY to your local .env for publisher headlines."

    history_articles = []
    for row in rows:
        live_item = _live_article(row["article_id"])
        if live_item:
            history_articles.append(live_item)
            continue
        if row["article_data"]:
            try:
                item = json.loads(row["article_data"])
                if isinstance(item, dict) and item.get("id"):
                    history_articles.append(item)
                    continue
            except json.JSONDecodeError:
                pass
        item = article_by_id.get(row["article_id"])
        if item:
            history_articles.append(item)
    history = [item["id"] for item in history_articles]

    is_live = source_mode in {"live", "live_cached"}
    if is_live:
        _remember_live_articles(candidates)
    stories = rank_articles(
        candidates,
        history,
        limit,
        trending=tab == "trending",
        history_articles=history_articles,
        preserve_source_order=is_live and (tab == "trending" or not history),
        use_ranker=not is_live,
    )
    return {
        "profile_id": profile_id,
        "tab": tab,
        "history_count": len(rows),
        "fallback": not history or tab == "trending",
        "source_mode": source_mode,
        "source_message": source_message,
        "articles": stories,
    }


@app.post("/api/articles/{article_id}/click")
def click(article_id: str, payload: ClickRequest):
    article = article_by_id.get(article_id) or _live_article(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    history_item = {key: article[key] for key in ("id", "title", "category") if key in article}
    with connect() as db:
        profile = db.execute("SELECT id FROM profiles WHERE id=?", (payload.profile_id,)).fetchone()
        if profile is None:
            raise HTTPException(status_code=404, detail="Profile not found")
        db.execute(
            "INSERT INTO clicks(profile_id, article_id, clicked_at, article_data) VALUES (?, ?, ?, ?)",
            (payload.profile_id, article_id, datetime.now(timezone.utc).isoformat(), json.dumps(history_item)),
        )
    return {"ok": True, "article_id": article_id, "profile_id": payload.profile_id}


@app.get("/api/results")
def results():
    if not RESULTS_PATH.exists():
        return {"available": False, "status": "not_run", "message": "Run the MIND-small pipeline to populate measured results."}
    try:
        return {"available": True, "status": "ready", **json.loads(RESULTS_PATH.read_text(encoding="utf-8"))}
    except (OSError, json.JSONDecodeError):
        return {"available": False, "status": "error", "message": "The local evaluation file could not be read."}


@app.get("/api/metrics")
def request_metrics():
    with metrics_lock:
        samples = list(latencies)
    if not samples:
        return {"requests": 0, "p50_ms": None, "p95_ms": None}
    ordered = sorted(samples)
    return {"requests": len(samples), "p50_ms": round(ordered[int(0.50 * (len(ordered) - 1))], 2), "p95_ms": round(ordered[int(0.95 * (len(ordered) - 1))], 2)}
