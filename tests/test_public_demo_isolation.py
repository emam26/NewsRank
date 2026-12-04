from uuid import uuid4
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from newsrank import api


def _enable_public_demo(monkeypatch, tmp_path, fetch=None):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "public-demo.sqlite")
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", True)
    monkeypatch.setattr(api, "SESSION_SECRET", b"s" * 32)
    monkeypatch.setattr(api, "SESSION_TTL_SECONDS", 3600)
    monkeypatch.setattr(api, "COOKIE_SECURE", True)
    if fetch:
        monkeypatch.setattr(api, "fetch_headlines", fetch)


def test_public_sessions_own_profiles_and_history(tmp_path, monkeypatch):
    story = {"id": "session-story", "title": "Session isolation story", "category": "World",
             "url": "https://publisher.example/story", "source_name": "Publisher", "provider_rank": 0}
    _enable_public_demo(monkeypatch, tmp_path,
                        lambda _category, *, country="", force_refresh=False: ([story], "live"))
    with TestClient(api.app, base_url="https://testserver") as first, TestClient(api.app, base_url="https://testserver") as second:
        assert first.get("/api/profiles").status_code == 401
        a = first.post("/api/session")
        b = second.post("/api/session")
        assert a.status_code == b.status_code == 200
        profile_a = a.json()["profile"]["id"]
        profile_b = b.json()["profile"]["id"]
        assert profile_a != profile_b
        assert a.headers["cache-control"] == "private, no-store"
        assert "httponly" in a.headers["set-cookie"].lower()
        assert "secure" in a.headers["set-cookie"].lower()

        served = first.get("/api/feed", params={"profile_id": profile_a, "category": "all"})
        assert served.status_code == 200
        impression_id = served.json()["impression_id"]
        assert first.get("/api/history", params={"profile_id": profile_a}).status_code == 200
        assert second.get("/api/history", params={"profile_id": profile_a}).status_code == 403
        assert first.get("/api/history", params={"profile_id": profile_b}).status_code == 403
        assert second.get("/api/feed", params={"profile_id": profile_a}).status_code == 403
        event = {"event_id": str(uuid4()), "impression_id": impression_id, "profile_id": profile_a,
                 "article_id": story["id"], "event_type": "preview_open"}
        assert second.post("/api/events", json=event).status_code == 403
        assert second.delete("/api/history", params={"profile_id": profile_a}).status_code == 403

        aggregate = second.get("/api/engagement").json()
        assert aggregate["served_items"] == 0
        assert "disabled" in aggregate["note"]
        assert first.get("/api/ready").json()["database"] == "sqlite"


def test_public_session_expiry_rejects_old_cookie_and_cleans_private_history(tmp_path, monkeypatch):
    from newsrank import public_sessions

    _enable_public_demo(monkeypatch, tmp_path,
                        lambda _category, *, country="", force_refresh=False: ([], "demo"))
    current = [1000]
    monkeypatch.setattr(public_sessions.time, "time", lambda: current[0])
    with TestClient(api.app, base_url="https://testserver") as client:
        session = client.post("/api/session").json()
        profile_id = session["profile"]["id"]
        assert client.get("/api/profiles").status_code == 200
        cookie = client.cookies.get(api.SESSION_COOKIE)
        current[0] += 3601
        assert client.get("/api/history", params={"profile_id": profile_id},
                          headers={"Cookie": f"{api.SESSION_COOKIE}={cookie}"}).status_code == 401
        replacement = client.post("/api/session").json()
        assert replacement["profile"]["id"] != profile_id
        with api.connect() as db:
            assert db.execute("SELECT 1 FROM profiles WHERE id=?", (profile_id,)).fetchone() is None


def test_concurrent_session_expiry_and_feed_creation_leaves_no_orphan(tmp_path, monkeypatch):
    _enable_public_demo(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "last_public_session_cleanup", 0.0)
    with TestClient(api.app, base_url="https://testserver") as old_reader, TestClient(api.app, base_url="https://testserver") as new_reader:
        original = old_reader.post("/api/session").json()
        old_profile = original["profile"]["id"]
        token = old_reader.cookies.get(api.SESSION_COOKIE)
        new_reader.cookies.set(api.SESSION_COOKIE, token, path="/api")
        expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        with api.connect(write=True) as db:
            db.execute("UPDATE public_sessions SET expires_at=? WHERE profile_id=?", (expired, old_profile))

        monkeypatch.setattr(api, "last_public_session_cleanup", 0.0)
        from threading import Barrier
        gate = Barrier(2)

        def request_feed():
            gate.wait(timeout=5)
            return old_reader.get("/api/feed", params={"profile_id": old_profile}).status_code

        def renew_session():
            gate.wait(timeout=5)
            return new_reader.post("/api/session")

        with ThreadPoolExecutor(max_workers=2) as pool:
            feed_result = pool.submit(request_feed)
            renew_result = pool.submit(renew_session)
            assert feed_result.result(timeout=10) == 401
            renewed = renew_result.result(timeout=10)
        assert renewed.status_code == 200
        assert renewed.json()["profile"]["id"] != old_profile
        with api.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM profiles WHERE id=?", (old_profile,)).fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM public_sessions WHERE profile_id=?", (old_profile,)).fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM impressions WHERE profile_id=?", (old_profile,)).fetchone()[0] == 0


def test_request_body_size_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "request-limit.sqlite")
    api.initialize_db()
    with TestClient(api.app) as client:
        response = client.post("/api/search", content=b"x" * (api.MAX_REQUEST_BYTES + 1),
                               headers={"content-type": "application/json"})
    assert response.status_code == 413


def test_chunked_request_body_stops_reading_once_limit_is_crossed(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "chunked-request-limit.sqlite")
    api.initialize_db()
    consumed = []

    async def chunks():
        consumed.append(1)
        yield b"x" * api.MAX_REQUEST_BYTES
        consumed.append(2)
        yield b"y"
        consumed.append(3)
        raise AssertionError("The middleware should stop before consuming the rest of an oversized request")

    async def request():
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.post("/api/search", content=chunks(), headers={"content-type": "application/json"})

    response = asyncio.run(request())
    assert response.status_code == 413
    assert consumed == [1, 2]


@pytest.mark.parametrize(
    ("origins", "message"),
    [
        (set(), "explicit NEWSRANK_CORS_ORIGINS"),
        ({"*"}, "wildcard"),
        ({"http://reader.example"}, "HTTPS"),
    ],
)
def test_production_cors_rejects_missing_wildcard_or_http_origins(monkeypatch, origins, message):
    monkeypatch.setattr(api, "PRODUCTION_MODE", True)
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", False)
    monkeypatch.setattr(api, "configured_origins", origins)
    with pytest.raises(RuntimeError, match=message):
        api.validate_runtime_config()


def test_public_production_requires_secure_cookie(monkeypatch):
    monkeypatch.setattr(api, "PRODUCTION_MODE", True)
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", True)
    monkeypatch.setattr(api, "SESSION_SECRET", b"s" * 32)
    monkeypatch.setattr(api, "configured_origins", {"https://reader.example"})
    monkeypatch.setattr(api, "COOKIE_SAMESITE", "lax")
    monkeypatch.setattr(api, "COOKIE_SECURE", False)
    with pytest.raises(RuntimeError, match="must be Secure"):
        api.validate_runtime_config()


def test_production_requires_public_reader_and_postgresql(monkeypatch):
    monkeypatch.setattr(api, "PRODUCTION_MODE", True)
    monkeypatch.setattr(api, "configured_origins", {"https://reader.example"})
    monkeypatch.setattr(api, "COOKIE_SAMESITE", "lax")
    monkeypatch.setattr(api, "COOKIE_SECURE", True)
    monkeypatch.setattr(api, "SESSION_SECRET", b"s" * 32)
    monkeypatch.setenv("NEWSRANK_DB_BACKEND", "sqlite")
    monkeypatch.delenv("NEWSRANK_DATABASE_URL", raising=False)

    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", False)
    with pytest.raises(RuntimeError, match="NEWSRANK_PUBLIC_DEMO=true"):
        api.validate_runtime_config()

    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", True)
    with pytest.raises(RuntimeError, match="requires NEWSRANK_DB_BACKEND=postgresql"):
        api.validate_runtime_config()
    monkeypatch.setenv("NEWSRANK_DB_BACKEND", "postgresql")
    monkeypatch.setenv("NEWSRANK_DATABASE_URL", "postgresql://synthetic:local@127.0.0.1/newsrank_test")
    api.validate_runtime_config()


def test_readiness_rejects_an_unexpected_schema_version(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "schema-version.sqlite")
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", False)
    api.initialize_db()
    monkeypatch.setattr(api, "EXPECTED_SCHEMA_VERSION", api.EXPECTED_SCHEMA_VERSION + 1)
    with TestClient(api.app) as client:
        assert client.get("/api/ready").status_code == 503


def test_readiness_rejects_a_gapped_migration_history(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "gapped-schema.sqlite")
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", False)
    api.initialize_db()
    with api.connect(write=True) as db:
        db.execute("DELETE FROM schema_migrations WHERE version=4")
    with TestClient(api.app) as client:
        assert client.get("/api/ready").status_code == 503


def test_public_reader_routes_require_a_valid_session(tmp_path, monkeypatch):
    _enable_public_demo(monkeypatch, tmp_path)
    payload = {"event_id": str(uuid4()), "impression_id": str(uuid4()), "profile_id": "guest-missing",
               "article_id": "story", "event_type": "preview_open"}
    exposure = {**payload, "event_id": str(uuid4())}
    with TestClient(api.app, base_url="https://testserver") as client:
        assert client.get("/api/feed", params={"profile_id": "guest-missing"}).status_code == 401
        assert client.post("/api/search", json={"query": "climate", "profile_id": "guest-missing"}).status_code == 401
        assert client.get("/api/history", params={"profile_id": "guest-missing"}).status_code == 401
        assert client.delete("/api/history", params={"profile_id": "guest-missing"}).status_code == 401
        assert client.post("/api/events", json=payload).status_code == 401
        assert client.post("/api/exposures", json=exposure).status_code == 401
        assert client.post("/api/articles/world-01/click", json={"profile_id": "guest-missing"}).status_code == 401


def test_public_request_and_session_creation_rates_are_bounded(tmp_path, monkeypatch):
    _enable_public_demo(monkeypatch, tmp_path)
    monkeypatch.setattr(api, "PUBLIC_REQUESTS_PER_MINUTE", 1)
    monkeypatch.setattr(api, "SESSION_CREATIONS_PER_MINUTE", 1)
    api.rate_limit_windows.clear()
    with TestClient(api.app, base_url="https://testserver") as client:
        assert client.get("/api/health").status_code == 200
        limited = client.get("/api/health")
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) > 0

    monkeypatch.setattr(api, "PUBLIC_REQUESTS_PER_MINUTE", 100)
    api.rate_limit_windows.clear()
    with TestClient(api.app, base_url="https://testserver") as first:
        assert first.post("/api/session").status_code == 200
        first.cookies.clear()
        limited = first.post("/api/session")
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) > 0


def test_request_logs_rotate_and_omit_query_values(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", False)
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "request-log.sqlite")
    monkeypatch.setattr(api, "METRICS_PATH", tmp_path / "logs" / "requests.jsonl")
    monkeypatch.setattr(api, "MAX_REQUEST_LOG_BYTES", 220)
    with TestClient(api.app) as client:
        for _ in range(6):
            assert client.get("/api/health?token=must-not-be-recorded").status_code == 200

    current = api.METRICS_PATH
    previous = current.with_name(f"{current.name}.1")
    assert current.stat().st_size <= api.MAX_REQUEST_LOG_BYTES
    assert previous.stat().st_size <= api.MAX_REQUEST_LOG_BYTES
    lines = current.read_text(encoding="utf-8") + previous.read_text(encoding="utf-8")
    assert "must-not-be-recorded" not in lines
    assert "?token" not in lines
