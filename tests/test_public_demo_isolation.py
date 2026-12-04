from uuid import uuid4
import asyncio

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

