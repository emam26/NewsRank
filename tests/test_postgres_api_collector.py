"""End-to-end storage checks against an explicitly isolated synthetic PostgreSQL DB."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from newsrank import api, collect_headlines, storage


@pytest.fixture
def postgres_api(monkeypatch, tmp_path):
    url = os.getenv("NEWSRANK_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set NEWSRANK_TEST_POSTGRES_URL to an isolated newsrank_test database")
    parsed = urlsplit(url)
    if (parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or not unquote(parsed.path.lstrip("/")).startswith("newsrank_test")):
        pytest.fail("Use a loopback PostgreSQL database whose name starts with newsrank_test")
    psycopg = pytest.importorskip("psycopg")
    from psycopg import sql

    schema = "newsrank_test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    separator = "&" if "?" in url else "?"
    scoped_url = f"{url}{separator}options={quote(f'-csearch_path={schema}')}"
    monkeypatch.setenv("NEWSRANK_DB_BACKEND", "postgresql")
    monkeypatch.setenv("NEWSRANK_DATABASE_URL", scoped_url)
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "must-not-be-created.sqlite")
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", False)
    try:
        api.initialize_db()
        yield url, schema
    finally:
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        assert not api.DB_PATH.exists()


def _impression(profile_id="new"):
    impression_id = str(uuid4())
    article_id = "postgres-synthetic-story"
    with api.connect() as db:
        db.execute(
            "INSERT INTO impressions(id, profile_id, created_at, source_mode, ranking_mode, surface) VALUES (?, ?, ?, ?, ?, ?)",
            (impression_id, profile_id, datetime.now(timezone.utc).isoformat(), "test", "test", "for_you"),
        )
        db.execute(
            "INSERT INTO impression_items(impression_id, article_id, position, article_data, publisher_link_available) VALUES (?, ?, ?, ?, ?)",
            (impression_id, article_id, 1, '{"id":"postgres-synthetic-story"}', 1),
        )
    return impression_id, article_id


def test_postgres_api_event_idempotency_concurrency_history_and_restart(postgres_api):
    impression_id, article_id = _impression()
    event_id = uuid4()
    payload = api.EventRequest(event_id=event_id, impression_id=impression_id, profile_id="new",
                               article_id=article_id, event_type="preview_open")
    assert api.record_event(payload)["duplicate"] is False
    assert api.record_event(payload)["duplicate"] is True

    concurrent_id = uuid4()
    concurrent = api.EventRequest(event_id=concurrent_id, impression_id=impression_id, profile_id="new",
                                  article_id=article_id, event_type="preview_open")
    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(lambda _: api.record_event(concurrent), range(8)))
    assert sum(not item["duplicate"] for item in outcomes) == 1
    assert sum(item["duplicate"] for item in outcomes) == 7

    with pytest.raises(HTTPException) as conflict:
        api.record_event(api.EventRequest(event_id=event_id, impression_id=impression_id, profile_id="new",
                                          article_id=article_id, event_type="publisher_click"))
    assert conflict.value.status_code == 409
    with pytest.raises(HTTPException) as cross_kind_conflict:
        api.record_event(api.EventRequest(event_id=event_id, impression_id=impression_id, profile_id="new",
                                          article_id=article_id, event_type="save"))
    assert cross_kind_conflict.value.status_code == 409
    with api.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE event_id=?", (str(event_id),)).fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM event_id_registry WHERE event_id=?", (str(concurrent_id),)).fetchone()[0] == 1

    api.initialize_db()
    with api.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE profile_id='new'").fetchone()[0] == 2
    assert api.clear_interaction_history(profile_id="new")["ok"] is True
    with api.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE profile_id='new'").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM event_id_registry WHERE profile_id='new'").fetchone()[0] == 0


def test_postgres_readiness_and_public_session_isolation(postgres_api, monkeypatch):
    story = {"id": "pg-session-story", "title": "Synthetic session story", "category": "World",
             "url": "https://publisher.example/story", "source_name": "Publisher", "provider_rank": 0}
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([story], "live"))
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", True)
    monkeypatch.setattr(api, "SESSION_SECRET", b"p" * 32)
    monkeypatch.setattr(api, "SESSION_TTL_SECONDS", 3600)
    monkeypatch.setattr(api, "COOKIE_SECURE", True)
    readiness = api.readiness()
    assert readiness["database"] == "postgresql"
    assert readiness["schema_version"] == 3
    with TestClient(api.app, base_url="https://testserver") as first, TestClient(api.app, base_url="https://testserver") as second:
        assert first.get("/api/ready").json()["database"] == "postgresql"
        profile_a = first.post("/api/session").json()["profile"]["id"]
        profile_b = second.post("/api/session").json()["profile"]["id"]
        assert profile_a != profile_b
        served = first.get("/api/feed", params={"profile_id": profile_a, "category": "all"})
        assert served.status_code == 200
        fields = {"event_id": str(uuid4()), "impression_id": served.json()["impression_id"],
                  "profile_id": profile_a, "article_id": story["id"], "event_type": "preview_open"}
        assert first.post("/api/events", json=fields).status_code == 200
        assert second.post("/api/events", json=fields).status_code == 403
        assert second.get("/api/history", params={"profile_id": profile_a}).status_code == 403
        assert first.delete("/api/history", params={"profile_id": profile_a}).status_code == 200
        assert first.get("/api/history", params={"profile_id": profile_a}).json()["entries"] == []


def test_postgres_collector_upsert_freshness_and_retention(postgres_api, monkeypatch):
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    url = "https://publisher.example/postgres-collector-story"
    original_open = storage.open_database
    active_transactions = 0

    @contextmanager
    def tracked_open(config, **kwargs):
        nonlocal active_transactions
        with original_open(config, **kwargs) as db:
            active_transactions += 1
            try:
                yield db
            finally:
                active_transactions -= 1

    monkeypatch.setattr(storage, "open_database", tracked_open)

    def fetch(category):
        assert active_transactions == 0
        return [{"id": "collector-story", "title": "Synthetic collector story", "category": category,
                 "url": url, "source_name": "Publisher", "image_url": "https://publisher.example/image.jpg"}]

    assert collect_headlines.collect(api.DB_PATH, ("general", "world"), fetch=fetch, now=now) == {
        "general": "ok", "world": "ok"
    }
    cached = collect_headlines.read_cache(api.DB_PATH, "general", now=now + timedelta(hours=1))
    assert cached["status"] == "fresh"
    assert cached["articles"][0]["collection_categories"] == ["general", "world"]
    assert cached["last_success"] == now.isoformat()
    assert collect_headlines.read_cache(api.DB_PATH, "general", now=now + timedelta(hours=25))["status"] == "stale"

    assert collect_headlines.collect(api.DB_PATH, ("general",), fetch=lambda _: [], now=now + timedelta(days=8)) == {
        "general": "ok"
    }
    assert collect_headlines.read_cache(api.DB_PATH, "general", now=now + timedelta(days=8))["status"] == "empty"
