"""Reader email/password and optional Google OIDC sign-in; never grants admin roles."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import unicodedata
from threading import BoundedSemaphore
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import partial
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from .public_sessions import issue_session, verify_session

router = APIRouter(prefix="/api/auth")
FLOW_COOKIE = "newsrank_google_flow"
FLOW_TTL = 600
CALLBACK = "/api/auth/google/callback"
PRIVATE_ENDPOINTS = frozenset({
    "/api/results", "/api/research-evidence", "/api/source-health",
    "/api/collection-status", "/api/engagement", "/api/load-test",
    "/api/metrics", "/api/shadow-status",
})
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


def enabled() -> bool:
    return os.getenv("NEWSRANK_GOOGLE_OAUTH_ENABLED", "false").lower() == "true"


def password_enabled() -> bool:
    return os.getenv("NEWSRANK_PASSWORD_AUTH_ENABLED", "false").lower() == "true"


def accounts_enabled() -> bool:
    return enabled() or password_enabled()


def reader_origin() -> str:
    from . import api

    origin = os.getenv("NEWSRANK_FRONTEND_ORIGIN", "").strip().rstrip("/")
    parsed = urlsplit(origin)
    if (not api.PUBLIC_DEMO_MODE or len(api.SESSION_SECRET) < 32
            or origin not in api.cors_origins or parsed.scheme not in {"http", "https"}
            or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment):
        raise RuntimeError("Account sign-in requires isolated reader mode and an exact frontend origin")
    if parsed.scheme == "http" and (api.PRODUCTION_MODE or parsed.hostname not in {"localhost", "127.0.0.1"} or api.COOKIE_SECURE):
        raise RuntimeError("HTTP accounts are allowed only for local loopback development")
    if parsed.scheme == "https" and not api.COOKIE_SECURE:
        raise RuntimeError("HTTPS accounts require Secure cookies")
    if api.COOKIE_SAMESITE != "lax":
        raise RuntimeError("Account sign-in requires SameSite=lax")
    return origin


def password_configuration() -> str:
    from . import api

    if not password_enabled():
        raise RuntimeError("Password sign-in is not enabled")
    # Until email ownership verification and recovery exist, restrict password
    # account creation to local/staging development; never launch it publicly.
    if api.PRODUCTION_MODE:
        raise RuntimeError("Password sign-in requires email verification and recovery before production")
    return reader_origin()


@dataclass(frozen=True)
class Config:
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str = ""
    frontend_origin: str = ""


def configuration() -> Config:
    from . import api

    cfg = Config(
        os.getenv("NEWSRANK_GOOGLE_CLIENT_ID", "").strip(),
        os.getenv("NEWSRANK_GOOGLE_CLIENT_SECRET", "").strip(),
        os.getenv("NEWSRANK_GOOGLE_REDIRECT_URI", "").strip(),
        os.getenv("NEWSRANK_FRONTEND_ORIGIN", "").strip().rstrip("/"),
    )
    if not enabled() or not api.PUBLIC_DEMO_MODE or len(api.SESSION_SECRET) < 32:
        raise RuntimeError("Google sign-in requires isolated public-reader mode and a session secret")
    if not cfg.client_id or not cfg.client_secret or not cfg.frontend_origin or not cfg.redirect_uri:
        raise RuntimeError("Google sign-in configuration is incomplete")
    front, redirect = urlsplit(cfg.frontend_origin), urlsplit(cfg.redirect_uri)
    if (front.scheme not in {"http", "https"} or not front.hostname or front.username or front.password
            or front.path or front.query or front.fragment
            or redirect.scheme != front.scheme or redirect.hostname != front.hostname
            or redirect.username or redirect.password or redirect.path != CALLBACK
            or redirect.query or redirect.fragment):
        raise RuntimeError("Use a fixed same-host Google callback and an explicit frontend origin")
    if cfg.frontend_origin not in api.cors_origins:
        raise RuntimeError("Google sign-in frontend origin must be in the exact CORS allowlist")
    if front.scheme == "http" and (api.PRODUCTION_MODE or front.hostname not in {"localhost", "127.0.0.1"} or api.COOKIE_SECURE):
        raise RuntimeError("HTTP Google sign-in is allowed only for local loopback development")
    if front.scheme == "https" and not api.COOKIE_SECURE:
        raise RuntimeError("HTTPS sign-in requires Secure cookies")
    if api.COOKIE_SAMESITE != "lax":
        raise RuntimeError("Google sign-in requires SameSite=lax for the callback")
    if api.PRODUCTION_MODE and front.netloc != redirect.netloc:
        raise RuntimeError("Production Google sign-in requires same-origin proxy routing")
    return cfg


def _require_config() -> Config:
    try:
        return configuration()
    except (RuntimeError, ValueError):
        raise HTTPException(status_code=503, detail="Google sign-in is not configured") from None


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303, headers={
        "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
    })


def _failure(cfg: Config) -> RedirectResponse:
    response = _redirect(cfg.frontend_origin + "/login?error=oauth")
    response.delete_cookie(FLOW_COOKIE, path="/api/auth", secure=cfg.frontend_origin.startswith("https://"), httponly=True, samesite="lax")
    return response


def exchange_google_code(cfg: Config, code: str, verifier: str, nonce: str) -> str:
    """Exchange a one-time code and verify the signed Google ID token and nonce."""
    import requests
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2 import id_token

    with requests.Session() as client:
        token_response = client.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": cfg.client_id, "client_secret": cfg.client_secret,
            "redirect_uri": cfg.redirect_uri, "grant_type": "authorization_code",
            "code_verifier": verifier,
        }, timeout=8, allow_redirects=False)
        if token_response.status_code != 200:
            raise ValueError("Google code exchange failed")
        token = token_response.json().get("id_token")
        if not isinstance(token, str) or not 1 <= len(token) <= 16_384:
            raise ValueError("Missing ID token")
        claims = id_token.verify_oauth2_token(token, partial(GoogleRequest(session=client), timeout=8), cfg.client_id)
    if not isinstance(claims.get("nonce"), str) or not hmac.compare_digest(claims["nonce"], nonce):
        raise ValueError("OIDC nonce mismatch")
    if claims.get("azp", cfg.client_id) != cfg.client_id:
        raise ValueError("Unexpected authorized party")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not re.fullmatch(r"[\x21-\x7e]{1,255}", subject):
        raise ValueError("Invalid Google subject")
    return subject


@router.get("/status")
def status():
    try:
        configuration()
        available = True
    except (RuntimeError, ValueError):
        available = False
    try:
        password_configuration()
        password_available = True
    except (RuntimeError, ValueError):
        password_available = False
    return JSONResponse({"enabled": available, "provider": "google", "password_enabled": password_available},
                        headers={"Cache-Control": "no-store"})


@router.post("/google/start")
def start(request: Request):
    from . import api

    cfg = _require_config()
    if request.headers.get("origin") != cfg.frontend_origin:
        raise HTTPException(status_code=403, detail="Invalid sign-in origin")
    retry = api._rate_limit_retry_after(("oauth-start", api._client_key(request)), 10)
    if retry is not None:
        raise HTTPException(status_code=429, detail="Too many sign-in attempts", headers={"Retry-After": str(retry)})
    state, browser, verifier, nonce = (secrets.token_urlsafe(32) for _ in range(4))
    now = _utc()
    with api.connect(write=True) as db:
        db.execute("DELETE FROM oauth_flows WHERE expires_at<=?", (now.isoformat(),))
        db.execute("INSERT INTO oauth_flows VALUES (?, ?, ?, ?, ?)",
                   (_digest(state), _digest(browser), verifier, nonce, (now + timedelta(seconds=FLOW_TTL)).isoformat()))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": cfg.client_id, "redirect_uri": cfg.redirect_uri, "response_type": "code",
        "scope": "openid", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
    })
    response = _redirect(url)
    response.set_cookie(FLOW_COOKIE, browser, max_age=FLOW_TTL, path="/api/auth",
                        secure=api.COOKIE_SECURE, httponly=True, samesite="lax")
    return response


@router.get("/google/callback")
def callback(request: Request):
    from . import api

    cfg = _require_config()
    state, browser = request.query_params.get("state", ""), request.cookies.get(FLOW_COOKIE, "")
    code = request.query_params.get("code", "")
    if not _TOKEN.fullmatch(state) or not _TOKEN.fullmatch(browser):
        return _failure(cfg)
    # Consume the browser-bound state exactly once, before exchanging any code.
    with api.connect(write=True) as db:
        flow = db.execute("DELETE FROM oauth_flows WHERE state_hash=? AND browser_hash=? AND expires_at>? RETURNING verifier, nonce",
                          (_digest(state), _digest(browser), _utc().isoformat())).fetchone()
    if not flow or request.query_params.get("error") or not 1 <= len(code) <= 2048:
        return _failure(cfg)
    try:
        subject = exchange_google_code(cfg, code, flow["verifier"], flow["nonce"])
    except Exception:
        # Never log Google codes, tokens, secrets or upstream error details.
        return _failure(cfg)
    subject_hash = _digest("google:" + subject)
    profile_id = "account-" + subject_hash[:32]
    token = issue_session(api.SESSION_SECRET, ttl_seconds=api.SESSION_TTL_SECONDS, profile_id=subject_hash[:32])
    session = verify_session(token, api.SESSION_SECRET)
    now = _utc().isoformat()
    expiry = datetime.fromtimestamp(session["expires_at"], timezone.utc).isoformat()
    old = verify_session(request.cookies.get(api.SESSION_COOKIE, ""), api.SESSION_SECRET)
    with api.connect(write=True) as db:
        db.execute("INSERT INTO profiles(id, name, description) VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING",
                   (profile_id, "NewsRank reader", "Authenticated reader account"))
        db.execute("INSERT INTO oauth_accounts(subject_hash, profile_id, created_at) VALUES (?, ?, ?) ON CONFLICT(subject_hash) DO NOTHING",
                   (subject_hash, profile_id, now))
        if old:
            db.execute("DELETE FROM oauth_sessions WHERE session_hash=?", (_digest(old["session_id"]),))
        db.execute("INSERT INTO oauth_sessions VALUES (?, ?, ?, ?)", (_digest(session["session_id"]), profile_id, expiry, now))
    response = _redirect(cfg.frontend_origin + "/reader")
    response.delete_cookie(FLOW_COOKIE, path="/api/auth", secure=api.COOKIE_SECURE, httponly=True, samesite="lax")
    response.set_cookie(api.SESSION_COOKIE, token, max_age=api.SESSION_TTL_SECONDS, expires=api.SESSION_TTL_SECONDS,
                        secure=api.COOKIE_SECURE, httponly=True, samesite="lax", path="/api")
    return response


@router.post("/logout")
def logout(request: Request):
    from . import api

    try:
        if not accounts_enabled():
            raise RuntimeError("Account sign-in is not enabled")
        origin = reader_origin()
    except (RuntimeError, ValueError):
        raise HTTPException(status_code=503, detail="Account sign-in is not configured") from None
    if request.headers.get("origin") != origin:
        raise HTTPException(status_code=403, detail="Invalid sign-out origin")
    session = verify_session(request.cookies.get(api.SESSION_COOKIE, ""), api.SESSION_SECRET)
    if session:
        with api.connect(write=True) as db:
            db.execute("DELETE FROM oauth_sessions WHERE session_hash=?", (_digest(session["session_id"]),))
    response = _redirect(origin + "/")
    response.delete_cookie(api.SESSION_COOKIE, path="/api", secure=api.COOKIE_SECURE, httponly=True, samesite="lax")
    return response


# Password credentials share the existing reader-account/session identity
# tables. A password account is independent of any Google identity; do not
# link accounts by an unverified email address.
_PASSWORD_SLOTS = BoundedSemaphore(2)
_PASSWORD_MIN = 15
_PASSWORD_MAX = 128


def _password_hash(password: str, salt: str) -> str:
    # scrypt-v1: N=2^15, r=8, p=3; memory and worker concurrency are bounded.
    if not _PASSWORD_SLOTS.acquire(blocking=False):
        raise HTTPException(status_code=503, detail="Sign-in is busy. Please try again.")
    try:
        try:
            encoded = password.encode("utf-8")
        except UnicodeEncodeError:
            raise HTTPException(status_code=400, detail="Invalid password characters") from None
        return hashlib.scrypt(encoded, salt=bytes.fromhex(salt),
                              n=2**15, r=8, p=3, dklen=32, maxmem=64*1024*1024).hex()
    finally:
        _PASSWORD_SLOTS.release()


def _normalized_email(value) -> str:
    from email_validator import EmailNotValidError, validate_email

    if not isinstance(value, str) or len(value) > 254:
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    try:
        return validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False).normalized.casefold()
    except EmailNotValidError:
        raise HTTPException(status_code=400, detail="Enter a valid email address") from None


async def _credential_payload(request: Request) -> dict:
    # Parse explicitly so invalid JSON/Pydantic errors cannot reflect passwords.
    try:
        origin = password_configuration()
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="Email/password sign-in is not configured") from None
    if request.headers.get("origin") != origin:
        raise HTTPException(status_code=403, detail="Invalid sign-in origin")
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="Use JSON credentials")
    try:
        payload = await request.json()
    except (ValueError, UnicodeError):
        raise HTTPException(status_code=400, detail="Invalid account details") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid account details")
    return payload


def _limit_credentials(request: Request, action: str, email: str) -> None:
    from . import api

    for key, maximum in (((action, api._client_key(request)), 8),
                         ((action + "-email", _digest(email)), 5)):
        retry = api._rate_limit_retry_after(key, maximum)
        if retry is not None:
            raise HTTPException(status_code=429, detail="Too many attempts. Please try again later.",
                                headers={"Retry-After": str(retry)})


def _new_account_session(db, request: Request, profile_id: str) -> str:
    from . import api

    token = issue_session(api.SESSION_SECRET, ttl_seconds=api.SESSION_TTL_SECONDS,
                          profile_id=profile_id.removeprefix("account-"))
    session = verify_session(token, api.SESSION_SECRET)
    now = _utc().isoformat()
    expiry = datetime.fromtimestamp(session["expires_at"], timezone.utc).isoformat()
    old = verify_session(request.cookies.get(api.SESSION_COOKIE, ""), api.SESSION_SECRET)
    if old:
        db.execute("DELETE FROM oauth_sessions WHERE session_hash=?", (_digest(old["session_id"]),))
    db.execute("INSERT INTO oauth_sessions VALUES (?, ?, ?, ?)",
               (_digest(session["session_id"]), profile_id, expiry, now))
    return token


def _password_response(token: str) -> JSONResponse:
    from . import api

    response = JSONResponse({"ok": True}, headers={"Cache-Control": "private, no-store"})
    response.set_cookie(api.SESSION_COOKIE, token, max_age=api.SESSION_TTL_SECONDS,
                        expires=api.SESSION_TTL_SECONDS, secure=api.COOKIE_SECURE,
                        httponly=True, samesite="lax", path="/api")
    return response


def _register(request: Request, data: dict):
    from . import api

    email = _normalized_email(data.get("email"))
    _limit_credentials(request, "password-register", email)
    name, password = data.get("name"), data.get("password")
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 80
            or any(unicodedata.category(c).startswith("C") for c in name)):
        raise HTTPException(status_code=400, detail="Enter a name between 1 and 80 characters")
    if not isinstance(password, str) or not _PASSWORD_MIN <= len(password) <= _PASSWORD_MAX:
        raise HTTPException(status_code=400, detail="Use a password with 15 to 128 characters")
    if data.get("confirm_password") != password:
        raise HTTPException(status_code=400, detail="Passwords do not match")
    salt = secrets.token_hex(16)
    hashed = _password_hash(password, salt)
    profile_id = "account-" + secrets.token_hex(16)
    now = _utc().isoformat()
    with api.connect(write=True) as db:
        db.execute("INSERT INTO profiles(id, name, description) VALUES (?, ?, ?)",
                   (profile_id, name.strip(), "Authenticated reader account"))
        db.execute("INSERT INTO oauth_accounts(subject_hash, profile_id, created_at) VALUES (?, ?, ?)",
                   (_digest("password:" + profile_id), profile_id, now))
        created = db.execute(
            "INSERT INTO password_credentials(email, profile_id, salt, password_hash, created_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(email) DO NOTHING RETURNING profile_id",
            (email, profile_id, salt, hashed, now)).fetchone()
        if not created:
            # Roll back the new profile and account as one transaction.
            raise HTTPException(status_code=409, detail="Could not create account. Try logging in.")
        token = _new_account_session(db, request, profile_id)
    return _password_response(token)


def _login(request: Request, data: dict):
    from . import api

    email = _normalized_email(data.get("email"))
    _limit_credentials(request, "password-login", email)
    password = data.get("password")
    if not isinstance(password, str) or not 1 <= len(password) <= _PASSWORD_MAX:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    with api.connect() as db:
        row = db.execute("SELECT profile_id, salt, password_hash FROM password_credentials WHERE email=?", (email,)).fetchone()
    # Do the same bounded password computation even when the account is absent.
    actual = _password_hash(password, row["salt"] if row else "0" * 32)
    matched = hmac.compare_digest(actual, row["password_hash"] if row else "0" * 64)
    if not row or not matched:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    with api.connect(write=True) as db:
        token = _new_account_session(db, request, row["profile_id"])
    return _password_response(token)


@router.post("/register")
async def register(request: Request):
    return await run_in_threadpool(_register, request, await _credential_payload(request))


@router.post("/login")
async def login(request: Request):
    return await run_in_threadpool(_login, request, await _credential_payload(request))
