"""Bounded local GDELT metadata collection for a future scheduler."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from . import news_source, storage
from .postgres_migrations import migrate_postgresql

CATEGORIES = ("general", "world", "business", "technology", "science", "health", "sports", "entertainment")
FIELDS = ("id", "title", "category", "source_name", "url", "image_url", "published_at", "provider_name")
ROOT = Path(__file__).resolve().parents[2]
CACHE_RETENTION = timedelta(days=7)
FRESH_FOR = timedelta(hours=24)
COLLECTION_LEASE = "headlines"
COLLECTION_LEASE_FOR = timedelta(minutes=5)
_COLLECT_LOCK = Lock()


def collect(db_path: Path, categories=("general",), *, fetch=None, now=None):
    """Run one bounded collection; overlapping invocations return already_running."""
    categories = tuple(dict.fromkeys(categories))
    if not categories or len(categories) > len(CATEGORIES) or any(c not in CATEGORIES for c in categories):
        raise ValueError("Choose one or more supported categories")
    if not _COLLECT_LOCK.acquire(blocking=False):
        return {category: "already_running" for category in categories}
    try:
        return _collect_locked(db_path, categories, fetch=fetch, now=now)
    finally:
        _COLLECT_LOCK.release()


def _collect_locked(db_path: Path, categories, *, fetch=None, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    fetch = fetch or news_source._request_gdelt
    config = storage.DatabaseConfig.from_env(db_path)
    with storage.open_database(config, write=True) as db:
        if config.backend == "postgresql":
            migrate_postgresql(db)
        db.execute("CREATE TABLE IF NOT EXISTS collected_headlines (url TEXT PRIMARY KEY, metadata TEXT NOT NULL, last_seen TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS collection_status (category TEXT PRIMARY KEY, last_attempt TEXT NOT NULL, last_success TEXT, status TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS collection_leases (name TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at TEXT NOT NULL)")
    owner = uuid4().hex
    lease_time = datetime.now(timezone.utc)
    with storage.open_database(config, write=True) as db:
        acquired = db.execute(
            "INSERT INTO collection_leases(name, owner, expires_at) VALUES (?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET owner=excluded.owner, expires_at=excluded.expires_at "
            "WHERE collection_leases.expires_at<=?",
            (COLLECTION_LEASE, owner, (lease_time + COLLECTION_LEASE_FOR).isoformat(), lease_time.isoformat()),
        ).rowcount == 1
    if not acquired:
        return {category: "already_running" for category in categories}
    try:
        result = {}
        for category in categories:
            # Provider requests are made with no database transaction or connection open.
            try:
                articles = fetch(category)
                if not isinstance(articles, list):
                    raise ValueError("Invalid provider response")
            except (OSError, ValueError, TimeoutError, news_source.NewsSourceError):
                with storage.open_database(config, write=True) as db:
                    db.execute("INSERT INTO collection_status VALUES (?, ?, NULL, 'unavailable') ON CONFLICT(category) DO UPDATE SET last_attempt=excluded.last_attempt, status='unavailable'", (category, now.isoformat()))
                result[category] = "unavailable"
                continue
            with storage.open_database(config, write=True) as db:
                # Store headline metadata only; preserve category membership across provider pages.
                for article in articles[:10]:
                    if not isinstance(article, dict) or not str(article.get("url", "")).startswith("https://"):
                        continue
                    metadata = {key: article.get(key) for key in FIELDS}
                    previous = db.execute("SELECT metadata FROM collected_headlines WHERE url=?", (article["url"],)).fetchone()
                    try:
                        collection_categories = set(json.loads(previous[0]).get("collection_categories", [])) if previous else set()
                    except (TypeError, ValueError, json.JSONDecodeError):
                        collection_categories = set()
                    collection_categories.add(category)
                    metadata["collection_categories"] = sorted(collection_categories & set(CATEGORIES))
                    db.execute("INSERT INTO collected_headlines VALUES (?, ?, ?) ON CONFLICT(url) DO UPDATE SET metadata=excluded.metadata, last_seen=excluded.last_seen", (article["url"], json.dumps(metadata), now.isoformat()))
                db.execute("INSERT INTO collection_status VALUES (?, ?, ?, 'ok') ON CONFLICT(category) DO UPDATE SET last_attempt=excluded.last_attempt, last_success=excluded.last_success, status='ok'", (category, now.isoformat(), now.isoformat()))
            result[category] = "ok"
        with storage.open_database(config, write=True) as db:
            db.execute("DELETE FROM collected_headlines WHERE last_seen < ?", ((now - CACHE_RETENTION).isoformat(),))
        return result
    finally:
        with storage.open_database(config, write=True) as db:
            db.execute("DELETE FROM collection_leases WHERE name=? AND owner=?", (COLLECTION_LEASE, owner))


def read_cache(db_path: Path, category: str, *, now=None):
    """Read a bounded metadata-only cache entry and label its observed freshness."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or category not in CATEGORIES:
        raise ValueError("A supported category and timezone-aware time are required")
    now = now.astimezone(timezone.utc)
    config = storage.DatabaseConfig.from_env(db_path)
    if config.backend == "sqlite" and not Path(db_path).exists():
        return {"articles": [], "status": "empty", "cached_at": None, "last_success": None}
    cutoff = now - CACHE_RETENTION
    with storage.open_database(config) as db:
        try:
            rows = db.execute("SELECT metadata, last_seen FROM collected_headlines ORDER BY last_seen DESC LIMIT 100").fetchall()
            status = db.execute("SELECT last_success FROM collection_status WHERE category=?", (category,)).fetchone()
        except sqlite3.OperationalError:
            return {"articles": [], "status": "empty", "cached_at": None, "last_success": None}
    articles = []
    timestamps = []
    for row in rows:
        raw, seen_at = row["metadata"], row["last_seen"]
        try:
            timestamp = datetime.fromisoformat(seen_at).astimezone(timezone.utc)
            item = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if timestamp < cutoff or not isinstance(item, dict) or (category not in item.get("collection_categories", []) and str(item.get("category", "")).lower() != category):
            continue
        if not str(item.get("url", "")).startswith("https://") or not isinstance(item.get("title"), str):
            continue
        articles.append(item)
        timestamps.append(timestamp)
        if len(articles) == 10:
            break
    latest = max(timestamps) if timestamps else None
    last_success = status[0] if status else None
    return {
        "articles": articles,
        "status": "empty" if latest is None else "fresh" if now - latest <= FRESH_FOR else "stale",
        "cached_at": latest.isoformat() if latest else None,
        "last_success": last_success,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(os.getenv("NEWSRANK_DB_PATH", ROOT / "data" / "newsrank.db")))
    parser.add_argument("--category", action="append", choices=CATEGORIES)
    args = parser.parse_args()
    print(json.dumps(collect(args.db, args.category or ["general"])))


if __name__ == "__main__":
    main()
