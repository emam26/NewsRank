"""Synthetic provider responses; no network, Google credentials or real user data."""
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from newsrank import account_auth, api


def configure(monkeypatch):
    for key, value in {
        "NEWSRANK_GOOGLE_OAUTH_ENABLED": "true",
        "NEWSRANK_GOOGLE_CLIENT_ID": "synthetic-client",
        "NEWSRANK_GOOGLE_CLIENT_SECRET": "synthetic-secret",
        "NEWSRANK_GOOGLE_REDIRECT_URI": "https://testserver/api/auth/google/callback",
        "NEWSRANK_FRONTEND_ORIGIN": "https://testserver",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(api, "PUBLIC_DEMO_MODE", True)
    monkeypatch.setattr(api, "SESSION_SECRET", b"o" * 32)
    monkeypatch.setattr(api, "COOKIE_SECURE", True)
    monkeypatch.setattr(api, "COOKIE_SAMESITE", "lax")
    monkeypatch.setattr(api, "cors_origins", {"https://testserver"})
    monkeypatch.setattr(api, "last_public_session_cleanup", 0.0)
    monkeypatch.setattr(api, "rate_limit_windows", type(api.rate_limit_windows)())


def begin(client):
    response = client.post("/api/auth/google/start", headers={"Origin": "https://testserver"}, follow_redirects=False)
    assert response.status_code == 303
    assert urlsplit(response.headers["location"]).netloc == "accounts.google.com"
    params = parse_qs(urlsplit(response.headers["location"]).query)
    assert params["code_challenge_method"] == ["S256"]
    assert params["scope"] == ["openid"]
    return params


def complete(client, state, code="first"):
    return client.get("/api/auth/google/callback", params={"state": state, "code": code}, follow_redirects=False)


def account_roundtrip(monkeypatch):
    configure(monkeypatch)
    received = []
    def exchange(cfg, code, verifier, nonce):
        assert len(verifier) == len(nonce) == 43
        received.append((code, nonce))
        return "google-subject-" + code
    monkeypatch.setattr(account_auth, "exchange_google_code", exchange)
    with TestClient(api.app, base_url="https://testserver") as first, TestClient(api.app, base_url="https://testserver") as second:
        assert first.get("/api/auth/status").json()["enabled"]
        assert first.post("/api/auth/google/start", headers={"Origin": "https://evil.invalid"}).status_code == 403
        state = begin(first)["state"][0]
        assert complete(second, state).headers["location"].endswith("/login?error=oauth")
        assert not received
        result = complete(first, state)
        assert result.headers["location"] == "https://testserver/reader"
        assert "HttpOnly" in result.headers["set-cookie"]
        assert len(received) == 1
        assert complete(first, state).headers["location"].endswith("/login?error=oauth")
        profile = first.post("/api/session").json()
        first_id = profile["profile"]["id"]
        assert first_id.startswith("account-")
        assert profile["private_studio"] is True
        assert first.get("/api/results").status_code == 404
        assert first.get("/api/research-evidence").status_code == 404
        assert first.get("/api/metrics").status_code == 404
        assert first.get("/api/health").json() == {"status": "ok"}
        state2 = begin(second)["state"][0]
        assert complete(second, state2, "second").headers["location"].endswith("/reader")
        second_id = second.post("/api/session").json()["profile"]["id"]
        assert first_id != second_id
        assert second.get("/api/history", params={"profile_id": first_id}).status_code == 403
        cookie = first.cookies.get(api.SESSION_COOKIE)
        assert first.post("/api/auth/logout", headers={"Origin": "https://evil.invalid"}, follow_redirects=False).status_code == 403
        assert first.post("/api/auth/logout", headers={"Origin": "https://testserver"}, follow_redirects=False).status_code == 303
        assert first.get("/api/history", params={"profile_id": first_id}, headers={"Cookie": f"{api.SESSION_COOKIE}={cookie}"}).status_code == 401
        assert complete(first, begin(first)["state"][0]).headers["location"].endswith("/reader")
        assert first.post("/api/session").json()["profile"]["id"] == first_id
        assert first.get("/api/history", params={"profile_id": first_id}).status_code == 200
        with api.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM oauth_accounts").fetchone()[0] == 2
            assert db.execute("SELECT COUNT(*) FROM oauth_flows").fetchone()[0] == 0


def test_google_account_roundtrip_sqlite(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "oauth-test.sqlite")
    account_roundtrip(monkeypatch)


def test_oauth_disabled_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("NEWSRANK_GOOGLE_OAUTH_ENABLED", raising=False)
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "disabled.sqlite")
    with TestClient(api.app) as client:
        assert client.get("/api/auth/status").json() == {"enabled": False, "provider": "google", "password_enabled": False}
        assert client.post("/api/auth/google/start").status_code == 503
