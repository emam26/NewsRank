"""Real password hashing, synthetic local identities, no Google credentials."""
from fastapi.testclient import TestClient

from newsrank import api
from test_google_oauth import configure

ORIGIN = {"Origin": "https://testserver"}
PASSWORD = "synthetic correct horse battery staple"


def password_roundtrip(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setenv("NEWSRANK_GOOGLE_OAUTH_ENABLED", "false")
    monkeypatch.setenv("NEWSRANK_PASSWORD_AUTH_ENABLED", "true")
    details = {"name": "Synthetic Reader", "email": "reader@example.org",
               "password": PASSWORD, "confirm_password": PASSWORD}
    with TestClient(api.app, base_url="https://testserver") as first, TestClient(api.app, base_url="https://testserver") as second:
        status = first.get("/api/auth/status").json()
        assert status["password_enabled"] is True and status["enabled"] is False
        assert first.post("/api/auth/register", json=details, headers={"Origin": "https://evil.invalid"}).status_code == 403
        mismatch = {**details, "confirm_password": "different"}
        failure = first.post("/api/auth/register", json=mismatch, headers=ORIGIN)
        assert failure.status_code == 400 and PASSWORD not in failure.text
        result = first.post("/api/auth/register", json=details, headers=ORIGIN)
        assert result.status_code == 200 and "HttpOnly" in result.headers["set-cookie"]
        profile = first.post("/api/session").json()
        profile_id = profile["profile"]["id"]
        assert profile_id.startswith("account-") and profile["private_studio"] is True
        assert profile["profile"]["name"] == "Synthetic Reader"
        duplicate = second.post("/api/auth/register", json=details, headers=ORIGIN)
        assert duplicate.status_code == 409
        assert second.post("/api/auth/login", json={"email": details["email"], "password": "not the password"}, headers=ORIGIN).status_code == 401
        assert second.post("/api/auth/login", json={"email": "missing@example.org", "password": PASSWORD}, headers=ORIGIN).status_code == 401
        assert second.get("/api/history", params={"profile_id": profile_id}).status_code == 401
        second_result = second.post("/api/auth/register", json={**details, "email":"other@example.org"}, headers=ORIGIN)
        assert second_result.status_code == 200
        assert second.get("/api/history", params={"profile_id": profile_id}).status_code == 403
        assert first.get("/api/results").status_code == 404
        old = first.cookies.get(api.SESSION_COOKIE)
        assert first.post("/api/auth/logout", headers=ORIGIN, follow_redirects=False).status_code == 303
        assert first.get("/api/history", params={"profile_id": profile_id}, headers={"Cookie": f"{api.SESSION_COOKIE}={old}"}).status_code == 401
        assert first.post("/api/auth/login", json={"email": "READER@example.org", "password": PASSWORD}, headers=ORIGIN).status_code == 200
        assert first.post("/api/session").json()["profile"]["id"] == profile_id
        with api.connect() as db:
            row = db.execute("SELECT salt, password_hash FROM password_credentials WHERE email=?", (details["email"],)).fetchone()
            assert len(row["salt"]) == 32 and len(row["password_hash"]) == 64
            assert row["password_hash"] != PASSWORD
            assert db.execute("SELECT COUNT(*) FROM oauth_accounts").fetchone()[0] == 2


def test_password_roundtrip_sqlite(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "password.sqlite")
    password_roundtrip(monkeypatch)


def test_password_production_guard(monkeypatch):
    from newsrank import account_auth
    import pytest
    configure(monkeypatch)
    monkeypatch.setenv("NEWSRANK_PASSWORD_AUTH_ENABLED", "true")
    monkeypatch.setattr(api, "PRODUCTION_MODE", True)
    with pytest.raises(RuntimeError, match="email verification"):
        account_auth.password_configuration()
