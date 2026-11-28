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

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("NEWSRANK_DB_PATH", ROOT / "data" / "newsrank.db"))
RESULTS_PATH = Path(os.getenv("NEWSRANK_RESULTS_PATH", ROOT / "data" / "results" / "evaluation.json"))
METRICS_PATH = ROOT / "data" / "results" / "requests.jsonl"
ARTICLES = load_catalog()
article_by_id = {article["id"]: article for article in ARTICLES}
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


def initialize_db() -> None:
    with connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS clicks (id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, clicked_at TEXT NOT NULL)")
        profiles = [
            ("technology", "Technology reader", "Demo profile · follows AI, startups and science"),
            ("sports", "Sports reader", "Demo profile · follows football, cricket and tennis"),
            ("new", "New reader", "Demo profile · no reading history yet"),
        ]
        db.executemany("INSERT OR IGNORE INTO profiles VALUES (?, ?, ?)", profiles)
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
        rows = db.execute("SELECT article_id FROM clicks WHERE profile_id=? ORDER BY id DESC LIMIT 100", (profile_id,)).fetchall()
    history = [row["article_id"] for row in rows if row["article_id"] in article_by_id]
    stories = rank_articles(ARTICLES, history, limit, trending=tab == "trending")
    return {"profile_id": profile_id, "tab": tab, "history_count": len(rows), "fallback": not history or tab == "trending", "articles": stories}


@app.post("/api/articles/{article_id}/click")
def click(article_id: str, payload: ClickRequest):
    if article_id not in article_by_id:
        raise HTTPException(status_code=404, detail="Article not found")
    with connect() as db:
        profile = db.execute("SELECT id FROM profiles WHERE id=?", (payload.profile_id,)).fetchone()
        if profile is None:
            raise HTTPException(status_code=404, detail="Profile not found")
        db.execute("INSERT INTO clicks(profile_id, article_id, clicked_at) VALUES (?, ?, ?)", (payload.profile_id, article_id, datetime.now(timezone.utc).isoformat()))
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
