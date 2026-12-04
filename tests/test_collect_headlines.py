import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event

import pytest

from newsrank.collect_headlines import collect, read_cache


def test_collection_upsert_failure_and_retention(tmp_path):
    path = tmp_path / "cache.db"
    start = datetime(2026, 12, 4, tzinfo=timezone.utc)
    item = {"id": "1", "url": "https://news.example/1", "title": "Headline", "body": "never stored"}
    assert collect(path, ["general", "general"], fetch=lambda _: [item, item], now=start) == {"general": "ok"}
    assert collect(path, fetch=lambda _: [item], now=start + timedelta(days=1)) == {"general": "ok"}
    def fail(_):
        raise TimeoutError("secret must not be logged")
    assert collect(path, fetch=fail, now=start + timedelta(days=2)) == {"general": "unavailable"}
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT metadata FROM collected_headlines").fetchall()
        assert len(rows) == 1 and "body" not in json.loads(rows[0][0])
        status = db.execute("SELECT last_success, status FROM collection_status").fetchone()
        assert status == ((start + timedelta(days=1)).isoformat(), "unavailable")
    collect(path, fetch=lambda _: [], now=start + timedelta(days=9))
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM collected_headlines").fetchone()[0] == 0


def test_shared_collection_cache_is_deduplicated_and_freshness_labeled(tmp_path):
    path = tmp_path / "newsrank.sqlite"
    now = datetime(2026, 12, 4, 6, tzinfo=timezone.utc)

    def fetch(category):
        return [{"id": f"{category}-1", "title": f"Headline for {category}", "category": "World",
                 "source_name": "Publisher", "url": "https://publisher.example/story", "provider_name": "GDELT",
                 "body": "must not persist"}]

    assert collect(path, ["general", "world"], fetch=fetch, now=now) == {"general": "ok", "world": "ok"}
    fresh = read_cache(path, "world", now=now + timedelta(hours=24))
    assert fresh["status"] == "fresh"
    assert len(fresh["articles"]) == 1
    assert fresh["articles"][0]["collection_categories"] == ["general", "world"]
    assert "body" not in fresh["articles"][0]
    stale = read_cache(path, "world", now=now + timedelta(hours=24, seconds=1))
    assert stale["status"] == "stale"
    assert read_cache(path, "world", now=now + timedelta(days=8))["status"] == "empty"


def test_overlapping_collection_is_rejected_and_database_lease_is_respected(tmp_path):
    from newsrank import collect_headlines

    path = tmp_path / "overlap.sqlite"
    entered = Event()
    release = Event()
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)

    def slow_fetch(_category):
        entered.set()
        assert release.wait(5)
        return []

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(collect_headlines.collect, path, ("general",), fetch=slow_fetch, now=now)
        assert entered.wait(5)
        assert collect_headlines.collect(path, ("world",), fetch=lambda _: pytest.fail("overlapping fetch ran"), now=now) == {
            "world": "already_running"
        }
        release.set()
        assert first.result(timeout=5) == {"general": "ok"}

    lease_now = datetime.now(timezone.utc)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO collection_leases VALUES ('headlines', 'another-process', ?)",
                   ((lease_now + timedelta(minutes=5)).isoformat(),))
    assert collect_headlines.collect(path, ("general",), fetch=lambda _: pytest.fail("leased fetch ran"), now=now) == {
        "general": "already_running"
    }


def test_api_uses_scheduled_cache_only_for_global_failure_and_labels_staleness(tmp_path, monkeypatch):
    from newsrank import api

    monkeypatch.setattr(api, "DB_PATH", tmp_path / "newsrank.sqlite")
    api.initialize_db()
    now = datetime.now(timezone.utc) - timedelta(days=2)
    story = {"id": "scheduled-story", "title": "Scheduled cache story", "category": "World",
             "source_name": "Publisher", "url": "https://publisher.example/scheduled", "provider_name": "GDELT"}
    collect(api.DB_PATH, ["general"], fetch=lambda _category: [story], now=now)
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: ([], "unavailable"))

    fallback = api.feed(profile_id="new", category="all", limit=5)
    country = api.feed(profile_id="new", category="all", country="BD", limit=5)
    assert fallback["source_mode"] == "live_cached"
    assert fallback["articles"][0]["id"] == story["id"]
    assert "stale scheduled GDELT" in fallback["source_message"]
    assert country["source_mode"] == "unavailable"
    assert country["articles"] == []


def test_api_lifespan_runs_collection_only_when_interval_is_configured(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from newsrank import api

    monkeypatch.setattr(api, "DB_PATH", tmp_path / "scheduled.sqlite")
    monkeypatch.setenv("NEWSRANK_COLLECTION_INTERVAL_SECONDS", "60")
    started = Event()
    calls = []

    def collect_without_provider(db_path, categories):
        calls.append((db_path, tuple(categories)))
        started.set()
        return {}

    monkeypatch.setattr(api.collect_headlines, "collect", collect_without_provider)
    with TestClient(api.app) as client:
        assert client.get("/api/ready").status_code == 200
        assert started.wait(3)
        status = client.get("/api/collection-status").json()
        assert status["schedule"] == {"enabled": True, "interval_seconds": 60}
    assert len(calls) == 1
