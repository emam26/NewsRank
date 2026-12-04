"""Bounded local GDELT metadata collection for a future scheduler."""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import news_source

CATEGORIES = ("general", "world", "business", "technology", "science", "health", "sports", "entertainment")
FIELDS = ("id", "title", "category", "source_name", "url", "image_url", "published_at", "provider_name")


def collect(db_path: Path, categories=("general",), *, fetch=None, now=None):
    """Upsert metadata by source URL; retain last success separately from errors."""
    categories = tuple(dict.fromkeys(categories))
    if not categories or len(categories) > len(CATEGORIES) or any(c not in CATEGORIES for c in categories):
        raise ValueError("Choose one or more supported categories")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    fetch = fetch or news_source._request_gdelt
    with sqlite3.connect(db_path, timeout=10) as db:
        db.execute("CREATE TABLE IF NOT EXISTS collected_headlines (url TEXT PRIMARY KEY, metadata TEXT NOT NULL, last_seen TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS collection_status (category TEXT PRIMARY KEY, last_attempt TEXT NOT NULL, last_success TEXT, status TEXT NOT NULL)")
        result = {}
        for category in categories:
            try:
                articles = fetch(category)
                if not isinstance(articles, list):
                    raise ValueError("Invalid provider response")
                # Adapter enforces HTTPS and bounds; do not store descriptions or bodies.
                for article in articles[:10]:
                    if not isinstance(article, dict) or not str(article.get("url", "")).startswith("https://"):
                        continue
                    metadata = {key: article.get(key) for key in FIELDS}
                    db.execute("INSERT INTO collected_headlines VALUES (?, ?, ?) ON CONFLICT(url) DO UPDATE SET metadata=excluded.metadata, last_seen=excluded.last_seen", (article["url"], json.dumps(metadata), now.isoformat()))
                db.execute("INSERT INTO collection_status VALUES (?, ?, ?, 'ok') ON CONFLICT(category) DO UPDATE SET last_attempt=excluded.last_attempt, last_success=excluded.last_success, status='ok'", (category, now.isoformat(), now.isoformat()))
                result[category] = "ok"
            except (OSError, ValueError, TimeoutError, news_source.NewsSourceError):
                db.execute("INSERT INTO collection_status VALUES (?, ?, NULL, 'unavailable') ON CONFLICT(category) DO UPDATE SET last_attempt=excluded.last_attempt, status='unavailable'", (category, now.isoformat()))
                result[category] = "unavailable"
        db.execute("DELETE FROM collected_headlines WHERE last_seen < ?", ((now - timedelta(days=7)).isoformat(),))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/collected_headlines.db"))
    parser.add_argument("--category", action="append", choices=CATEGORIES)
    args = parser.parse_args()
    print(json.dumps(collect(args.db, args.category or ["general"])))


if __name__ == "__main__":
    main()
