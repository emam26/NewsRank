from __future__ import annotations

import asyncio
import json
import hashlib
import logging
import math
import os
import re
import sqlite3
import time
from typing import Annotated, Literal
from uuid import UUID, uuid4
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .features import FEATURE_CONTRACT_VERSION
from .recommender import TOPIC_PREFERENCE_BOOST, get_ranker_status, load_catalog, rank_articles
from .lightweight_contract import LIVE_QUALIFIED as LIGHTWEIGHT_LIVE_QUALIFIED, VERSION as LIGHTWEIGHT_CONTRACT_VERSION
from .news_source import (
    COUNTRIES,
    can_fetch_gnews_page,
    fetch_gnews_page,
    fetch_headlines,
    fetch_search_headlines,
    get_source_status,
    normalize_search_query,
)
from .related import related_coverage
from .public_sessions import issue_session, verify_session
from .account_schema import ACCOUNT_SCHEMA, PASSWORD_SCHEMA
from . import account_auth
from . import collect_headlines, storage
from .collect_headlines import CATEGORIES as COLLECTION_CATEGORIES, read_cache as read_collected_headlines
from .postgres_migrations import SCHEMA_VERSION as EXPECTED_SCHEMA_VERSION, migrate_postgresql

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("NEWSRANK_DB_PATH", ROOT / "data" / "newsrank.db"))
RESULTS_PATH = Path(os.getenv("NEWSRANK_RESULTS_PATH", ROOT / "data" / "results" / "evaluation.json"))
PUBLIC_DEMO_MODE = os.getenv("NEWSRANK_PUBLIC_DEMO", "false").lower() in {"1", "true", "yes"}
PRODUCTION_MODE = os.getenv("NEWSRANK_ENV", "development").lower() == "production"
SESSION_COOKIE = "newsrank_session"
SESSION_SECRET = os.getenv("NEWSRANK_SESSION_SECRET", "").encode("utf-8")
SESSION_TTL_SECONDS = min(max(int(os.getenv("NEWSRANK_SESSION_TTL_SECONDS", "604800")), 300), 604800)
COOKIE_SAMESITE = os.getenv("NEWSRANK_COOKIE_SAMESITE", "lax").lower()
COOKIE_SECURE = os.getenv("NEWSRANK_COOKIE_SECURE", "true" if PRODUCTION_MODE else "false").lower() in {"1", "true", "yes"}
MAX_REQUEST_BYTES = 64 * 1024
MAX_REQUEST_LOG_BYTES = 10 * 1024 * 1024
MAX_RATE_LIMIT_KEYS = 4096
PUBLIC_REQUESTS_PER_MINUTE = 120
SESSION_CREATIONS_PER_MINUTE = 10
RATE_LIMIT_WINDOW_SECONDS = 60
SHADOW_ENABLED = os.getenv("NEWSRANK_SHADOW_ENABLED", "false").lower() in {"1", "true", "yes"}
LOAD_TEST_PATH = ROOT / "data" / "results" / "load_test.json"
METRICS_PATH = Path(os.getenv("NEWSRANK_METRICS_PATH", ROOT / "data" / "results" / "requests.jsonl"))
ARTICLES = load_catalog()
article_by_id = {article["id"]: article for article in ARTICLES}
live_article_by_id: dict[str, tuple[float, dict]] = {}
article_cache_lock = Lock()
ARTICLE_CACHE_SECONDS = 2 * 60 * 60
MAX_CACHED_ARTICLES = 30
RELATED_COVERAGE_NOTE = "Related IDs compare title similarity among headlines in this response page. They are discovery hints; they do not verify accuracy or independent corroboration."
latencies = deque(maxlen=2000)
metrics_lock = Lock()
rate_limit_lock = Lock()
rate_limit_windows: OrderedDict[tuple[str, str], tuple[float, int]] = OrderedDict()
FEED_SNAPSHOT_TTL_SECONDS = 30 * 60
MAX_FEED_SNAPSHOTS = 100
feed_snapshots: dict[str, tuple[float, dict]] = {}
feed_snapshot_lock = Lock()
public_session_cleanup_lock = Lock()
last_public_session_cleanup = 0.0
logger = logging.getLogger("newsrank.api")


def collection_interval_seconds() -> int:
    raw = os.getenv("NEWSRANK_COLLECTION_INTERVAL_SECONDS", "0").strip()
    try:
        interval = int(raw)
    except ValueError as error:
        raise RuntimeError("NEWSRANK_COLLECTION_INTERVAL_SECONDS must be an integer") from error
    if not 0 <= interval <= 86_400:
        raise RuntimeError("NEWSRANK_COLLECTION_INTERVAL_SECONDS must be between 0 and 86400")
    return interval


def _rate_limit_retry_after(key: tuple[str, str], limit: int, window_seconds: int = RATE_LIMIT_WINDOW_SECONDS) -> int | None:
    now = time.monotonic()
    window_start = now - (now % window_seconds)
    with rate_limit_lock:
        for saved_key, (saved_window, _) in list(rate_limit_windows.items()):
            if now - saved_window >= window_seconds:
                rate_limit_windows.pop(saved_key, None)
        window, count = rate_limit_windows.get(key, (window_start, 0))
        if window != window_start:
            window, count = window_start, 0
        if count >= limit:
            return max(1, math.ceil(window + window_seconds - now))
        rate_limit_windows[key] = (window, count + 1)
        rate_limit_windows.move_to_end(key)
        while len(rate_limit_windows) > MAX_RATE_LIMIT_KEYS:
            rate_limit_windows.popitem(last=False)
    return None


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _append_bounded_request_log(record: dict) -> None:
    try:
        METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, separators=(",", ":")) + "\n"
        current_size = METRICS_PATH.stat().st_size if METRICS_PATH.exists() else 0
        if current_size + len(line.encode("utf-8")) > MAX_REQUEST_LOG_BYTES:
            previous = METRICS_PATH.with_name(f"{METRICS_PATH.name}.1")
            previous.unlink(missing_ok=True)
            if METRICS_PATH.exists():
                os.replace(METRICS_PATH, previous)
        with METRICS_PATH.open("a", encoding="utf-8") as out:
            out.write(line)
    except OSError:
        pass


async def _scheduled_collection_loop(interval: int) -> None:
    while True:
        try:
            await asyncio.to_thread(collect_headlines.collect, DB_PATH, COLLECTION_CATEGORIES)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning("Scheduled news collection failed (%s)", type(error).__name__)
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_runtime_config()
    initialize_db()
    interval = collection_interval_seconds()
    task = asyncio.create_task(_scheduled_collection_loop(interval)) if interval else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="NewsRank API", version="0.1.0", lifespan=lifespan)
app.include_router(account_auth.router)
configured_origins = {origin.strip() for origin in os.getenv("NEWSRANK_CORS_ORIGINS", "").split(",") if origin.strip()}
cors_origins = configured_origins if PRODUCTION_MODE else {"http://localhost:5175", "http://127.0.0.1:5175", *configured_origins}
app.add_middleware(CORSMiddleware, allow_origins=sorted(cors_origins), allow_credentials=True,
                   allow_methods=["GET", "POST", "DELETE", "OPTIONS"], allow_headers=["Content-Type"])


def validate_runtime_config() -> None:
    collection_interval_seconds()
    if account_auth.enabled():
        account_auth.configuration()
    if account_auth.password_enabled():
        account_auth.password_configuration()
    if "*" in configured_origins:
        raise RuntimeError("NEWSRANK_CORS_ORIGINS cannot contain a wildcard")
    if PUBLIC_DEMO_MODE:
        if len(SESSION_SECRET) < 32:
            raise RuntimeError("NEWSRANK_SESSION_SECRET must contain at least 32 bytes in public-demo mode")
        if COOKIE_SAMESITE not in {"lax", "strict", "none"}:
            raise RuntimeError("NEWSRANK_COOKIE_SAMESITE must be lax, strict, or none")
        if (COOKIE_SAMESITE == "none" or PRODUCTION_MODE) and not COOKIE_SECURE:
            raise RuntimeError("Public cross-site or production session cookies must be Secure")
    if PRODUCTION_MODE:
        if not configured_origins or any(origin == "*" for origin in configured_origins):
            raise RuntimeError("Production requires explicit NEWSRANK_CORS_ORIGINS without wildcards")
        if any(not origin.startswith("https://") for origin in configured_origins):
            raise RuntimeError("Production CORS origins must use HTTPS")
        if not PUBLIC_DEMO_MODE:
            raise RuntimeError("Production requires NEWSRANK_PUBLIC_DEMO=true")
        if storage.DatabaseConfig.from_env(DB_PATH).backend != "postgresql":
            raise RuntimeError("Production requires NEWSRANK_DB_BACKEND=postgresql")


def current_public_session(request: Request) -> dict | None:
    if not PUBLIC_DEMO_MODE:
        return None
    _cleanup_expired_public_sessions_if_due()
    try:
        session = verify_session(request.cookies.get(SESSION_COOKIE, ""), SESSION_SECRET)
    except ValueError:
        return None
    if not session:
        return None
    profile_id = f"guest-{session['profile_id']}"
    session_hash = hashlib.sha256(session["session_id"].encode("ascii")).hexdigest()
    with connect() as db:
        row = db.execute("SELECT expires_at FROM public_sessions WHERE session_hash=? AND profile_id=?",
                         (session_hash, profile_id)).fetchone()
        if not row and account_auth.accounts_enabled():
            profile_id = f"account-{session['profile_id']}"
            row = db.execute("SELECT expires_at FROM oauth_sessions WHERE session_hash=? AND profile_id=?",
                             (session_hash, profile_id)).fetchone()
    expires_at = datetime.fromtimestamp(session["expires_at"], timezone.utc).isoformat()
    if not row or row["expires_at"] != expires_at:
        return None
    return {**session, "profile_id": profile_id}


def authorize_profile(request: Request, requested_profile_id: str) -> None:
    if not PUBLIC_DEMO_MODE:
        return
    session = current_public_session(request)
    if not session:
        raise HTTPException(status_code=401, detail="A valid reader session is required")
    if requested_profile_id != session["profile_id"]:
        raise HTTPException(status_code=403, detail="This profile belongs to another reader session")


@app.middleware("http")
async def enforce_request_bounds(request: Request, call_next):
    if (PRODUCTION_MODE or account_auth.accounts_enabled()) and request.url.path.rstrip("/") in account_auth.PRIVATE_ENDPOINTS:
        return JSONResponse({"detail": "Not found"}, status_code=404, headers={"Cache-Control": "no-store"})
    if PUBLIC_DEMO_MODE and request.url.path.startswith("/api/"):
        retry_after = _rate_limit_retry_after(("public", _client_key(request)), PUBLIC_REQUESTS_PER_MINUTE)
        if retry_after is not None:
            return JSONResponse({"detail": "Too many requests"}, status_code=429,
                                headers={"Retry-After": str(retry_after)})
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_REQUEST_BYTES:
                return JSONResponse({"detail": "Request body is too large"}, status_code=413)
        except ValueError:
            return JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)

    chunks = bytearray()
    receive = request.receive
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return JSONResponse({"detail": "Request disconnected"}, status_code=400)
        chunk = message.get("body", b"")
        if len(chunks) + len(chunk) > MAX_REQUEST_BYTES:
            return JSONResponse({"detail": "Request body is too large"}, status_code=413)
        chunks.extend(chunk)
        if not message.get("more_body", False):
            break
    body = bytes(chunks)

    async def replay_body():
        return {"type": "http.request", "body": body, "more_body": False}

    request._receive = replay_body
    response = await call_next(request)
    if PUBLIC_DEMO_MODE and request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Cookie"
    return response


def connect(*, write=False):
    """Open one bounded transaction against the explicitly configured backend."""
    config = storage.DatabaseConfig.from_env(DB_PATH)
    return storage.open_database(config, write=write)


def _lock_profile_for_write(db, profile_id: str):
    statement = "SELECT id FROM profiles WHERE id=?"
    if db.backend == "postgresql":
        statement += " FOR UPDATE"
    profile = db.execute(statement, (profile_id,)).fetchone()
    if profile is None:
        raise HTTPException(status_code=401 if PUBLIC_DEMO_MODE else 404,
                            detail="A valid reader profile is required" if PUBLIC_DEMO_MODE else "Profile not found")
    return profile


def _remember_live_articles(articles: list[dict]) -> None:
    now = time.monotonic()
    with article_cache_lock:
        for article_id, (saved_at, _) in list(live_article_by_id.items()):
            if now - saved_at >= ARTICLE_CACHE_SECONDS:
                del live_article_by_id[article_id]
        for article in articles:
            live_article_by_id[article["id"]] = (now, article)
        while len(live_article_by_id) > MAX_CACHED_ARTICLES:
            oldest = min(live_article_by_id, key=lambda key: live_article_by_id[key][0])
            del live_article_by_id[oldest]


def _live_article(article_id: str) -> dict | None:
    with article_cache_lock:
        cached = live_article_by_id.get(article_id)
        if not cached:
            return None
        saved_at, article = cached
        if time.monotonic() - saved_at >= ARTICLE_CACHE_SECONDS:
            del live_article_by_id[article_id]
            return None
        return article


def _store_feed_snapshot(articles: list[dict], metadata: dict, context: dict) -> str:
    now = time.monotonic()
    with feed_snapshot_lock:
        for snapshot_id, (created_at, _) in list(feed_snapshots.items()):
            if now - created_at >= FEED_SNAPSHOT_TTL_SECONDS:
                del feed_snapshots[snapshot_id]
        while len(feed_snapshots) >= MAX_FEED_SNAPSHOTS:
            oldest = min(feed_snapshots, key=lambda key: feed_snapshots[key][0])
            del feed_snapshots[oldest]
        snapshot_id = uuid4().hex
        feed_snapshots[snapshot_id] = (now, {"articles": articles, "metadata": metadata, **context, "page_lock": Lock()})
    return snapshot_id


def _get_feed_snapshot(snapshot_id: str, profile_id: str) -> dict:
    now = time.monotonic()
    with feed_snapshot_lock:
        item = feed_snapshots.get(snapshot_id)
        if not item or now - item[0] >= FEED_SNAPSHOT_TTL_SECONDS:
            feed_snapshots.pop(snapshot_id, None)
            raise HTTPException(status_code=410, detail="This feed expired. Refresh to start a new feed.")
        snapshot = item[1]
        if snapshot["metadata"]["profile_id"] != profile_id:
            raise HTTPException(status_code=404, detail="Feed not found for this profile")
        return snapshot


def _feed_snapshot_page(snapshot_id: str, snapshot: dict, offset: int, limit: int,
                        excluded_ids: set[str], provider_page: int = 0) -> tuple[list[dict], str | None, bool]:
    articles = snapshot["articles"]
    if offset > len(articles):
        raise HTTPException(status_code=400, detail="Invalid feed cursor")
    page = []
    next_offset = offset
    for article in articles[offset:]:
        next_offset += 1
        if article["id"] in excluded_ids:
            continue
        page.append(dict(article))
        if len(page) == limit:
            break
    has_more = any(article["id"] not in excluded_ids for article in articles[next_offset:]) or provider_page > 0
    next_cursor = f"{snapshot_id}:{next_offset}:{provider_page}" if has_more else None
    return page, next_cursor, has_more


def _mark_previously_exposed(articles: list[dict], profile_id: str, snapshot_started_at: str) -> list[dict]:
    article_ids = list(dict.fromkeys(article["id"] for article in articles if article.get("id")))
    if not article_ids:
        return [{**article, "previously_exposed": False} for article in articles]
    placeholders = ",".join("?" for _ in article_ids)
    with connect() as db:
        rows = db.execute(
            f"SELECT DISTINCT article_id FROM exposures WHERE profile_id=? AND created_at<? AND article_id IN ({placeholders})",
            (profile_id, snapshot_started_at, *article_ids),
        ).fetchall()
    previously_exposed = {row[0] for row in rows}
    return [{**article, "previously_exposed": article["id"] in previously_exposed} for article in articles]


def _stored_article(article: dict) -> dict:
    """Keep only headline metadata in local impression history; never store article bodies."""
    allowed = ("id", "title", "category", "subcategory", "source_name", "provider_name", "url", "image_url", "published_at", "tone", "reason", "related_ids")
    return {key: article[key] for key in allowed if key in article}


def _normalize_mute_terms(values: list[str], *, max_terms: int = 20, max_length: int = 120) -> list[str]:
    if len(values) > max_terms:
        raise HTTPException(status_code=422, detail="Too many mute filters")
    normalized = set()
    for value in values:
        term = " ".join(str(value).split()).casefold()
        if not term:
            continue
        if len(term) > max_length:
            raise HTTPException(status_code=422, detail="Mute filters are too long")
        normalized.add(term)
    return sorted(normalized)


def _publisher_domain(value: str) -> str:
    candidate = value.strip()
    try:
        parsed = urlsplit(candidate if "://" in candidate else f"https://{candidate}")
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def _is_domain_mute(value: str) -> bool:
    candidate = _publisher_domain(value)
    return "." in candidate and bool(re.fullmatch(r"[a-z0-9.-]+", candidate))


def _story_is_muted(article: dict, muted_publishers: list[str], muted_title_phrases: list[str]) -> bool:
    title = " ".join(str(article.get("title") or "").split()).casefold()
    if any(phrase in title for phrase in muted_title_phrases):
        return True

    publisher_names = {
        " ".join(str(article.get(field) or "").split()).casefold()
        for field in ("source_name", "byline")
    }
    publisher_names.discard("")
    publisher_domains = {
        domain for domain in (
            _publisher_domain(str(article.get("source_url") or "")),
            _publisher_domain(str(article.get("url") or "")),
        ) if domain
    }
    for mute in muted_publishers:
        if _is_domain_mute(mute):
            domain = _publisher_domain(mute)
            if any(host == domain or host.endswith(f".{domain}") for host in publisher_domains):
                return True
        elif mute in publisher_names:
            return True
    return False


def _filter_muted_articles(
    articles: list[dict], muted_publishers: list[str], muted_title_phrases: list[str]
) -> tuple[list[dict], int]:
    kept = []
    muted_count = 0
    for article in articles:
        if _story_is_muted(article, muted_publishers, muted_title_phrases):
            muted_count += 1
        else:
            kept.append(article)
    return kept, muted_count


def _category_key(article: dict) -> str:
    return " ".join(str(article.get("category") or "Other").split()).casefold()


def _apply_category_spread(articles: list[dict], mode: str) -> list[dict]:
    """Reorder already-ranked stories without changing their model features or scores."""
    ranked = list(articles)
    if mode == "focused" or len(ranked) < 2:
        return ranked

    category_order: list[str] = []
    queues: dict[str, list[dict]] = {}
    for article in ranked:
        key = _category_key(article)
        if key not in queues:
            queues[key] = []
            category_order.append(key)
        queues[key].append(article)

    if mode == "broad":
        first_positions = []
        seen_categories = set()
        for position, article in enumerate(ranked):
            key = _category_key(article)
            if key not in seen_categories:
                seen_categories.add(key)
                first_positions.append(position)
        first_position_set = set(first_positions)
        return ([ranked[position] for position in first_positions]
                + [article for position, article in enumerate(ranked) if position not in first_position_set])
    if mode != "balanced":
        return ranked

    spread = []
    while any(queues[key] for key in category_order):
        for key in category_order:
            if queues[key]:
                spread.append(queues[key].pop(0))
    return spread


def _attach_related_ids(articles: list[dict]) -> list[dict]:
    matches = related_coverage(articles)
    return [{**article, "related_ids": matches.get(str(article.get("id") or ""), [])} for article in articles]


def _apply_sqlite_migrations(db) -> int:
    """Apply the small ordered SQLite schema upgrades used by local serving."""
    db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
    current = db.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]
    if current < 1:
        db.execute("CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS clicks (id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, clicked_at TEXT NOT NULL, article_data TEXT, event_type TEXT NOT NULL DEFAULT 'legacy_preview')")
        db.execute("CREATE TABLE IF NOT EXISTS impressions (id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, created_at TEXT NOT NULL, source_mode TEXT NOT NULL, ranking_mode TEXT NOT NULL, surface TEXT NOT NULL DEFAULT 'legacy')")
        db.execute("CREATE TABLE IF NOT EXISTS impression_items (impression_id TEXT NOT NULL, article_id TEXT NOT NULL, position INTEGER NOT NULL, article_data TEXT NOT NULL, publisher_link_available INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (impression_id, article_id), FOREIGN KEY (impression_id) REFERENCES impressions(id) ON DELETE CASCADE)")
        db.execute("CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY, impression_id TEXT NOT NULL, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, event_type TEXT NOT NULL CHECK (event_type IN ('preview_open', 'publisher_click')), created_at TEXT NOT NULL, article_data TEXT NOT NULL, FOREIGN KEY (impression_id, article_id) REFERENCES impression_items(impression_id, article_id) ON DELETE CASCADE)")
        db.execute("CREATE TABLE IF NOT EXISTS feedback_events (event_id TEXT PRIMARY KEY, impression_id TEXT NOT NULL, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, event_type TEXT NOT NULL CHECK (event_type IN ('save', 'unsave', 'hide', 'unhide')), created_at TEXT NOT NULL, FOREIGN KEY (impression_id, article_id) REFERENCES impression_items(impression_id, article_id) ON DELETE CASCADE)")
        db.execute("CREATE TABLE IF NOT EXISTS exposures (impression_id TEXT NOT NULL, article_id TEXT NOT NULL, event_id TEXT NOT NULL UNIQUE, profile_id TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (impression_id, article_id), FOREIGN KEY (impression_id, article_id) REFERENCES impression_items(impression_id, article_id) ON DELETE CASCADE)")
        db.execute("CREATE INDEX IF NOT EXISTS events_profile_time ON events(profile_id, created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS feedback_profile_time ON feedback_events(profile_id, created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS exposures_profile_story_time ON exposures(profile_id, article_id, created_at)")
        db.execute("CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        click_columns = {row[1] for row in db.execute("PRAGMA table_info(clicks)")}
        if "article_data" not in click_columns:
            db.execute("ALTER TABLE clicks ADD COLUMN article_data TEXT")
        if "event_type" not in click_columns:
            db.execute("ALTER TABLE clicks ADD COLUMN event_type TEXT NOT NULL DEFAULT 'legacy_preview'")
        item_columns = {row[1] for row in db.execute("PRAGMA table_info(impression_items)")}
        if "publisher_link_available" not in item_columns:
            db.execute("ALTER TABLE impression_items ADD COLUMN publisher_link_available INTEGER NOT NULL DEFAULT 0")
        impression_columns = {row[1] for row in db.execute("PRAGMA table_info(impressions)")}
        if "surface" not in impression_columns:
            db.execute("ALTER TABLE impressions ADD COLUMN surface TEXT NOT NULL DEFAULT 'legacy'")
        db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (1, ?)", (datetime.now(timezone.utc).isoformat(),))
        current = 1
    if current < 2:
        db.execute("CREATE TABLE IF NOT EXISTS public_sessions (session_hash TEXT PRIMARY KEY, profile_id TEXT NOT NULL UNIQUE, expires_at TEXT NOT NULL, created_at TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS collected_headlines (url TEXT PRIMARY KEY, metadata TEXT NOT NULL, last_seen TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS collection_status (category TEXT PRIMARY KEY, last_attempt TEXT NOT NULL, last_success TEXT, status TEXT NOT NULL)")
        db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (2, ?)", (datetime.now(timezone.utc).isoformat(),))
        current = 2
    if current < 3:
        collision = db.execute("SELECT 1 FROM events e JOIN feedback_events f ON f.event_id=e.event_id LIMIT 1").fetchone()
        if collision:
            raise RuntimeError("An event ID is already used by both interaction and feedback history")
        db.execute("CREATE TABLE event_id_registry (event_id TEXT PRIMARY KEY, event_kind TEXT NOT NULL CHECK (event_kind IN ('interaction', 'feedback')), impression_id TEXT NOT NULL REFERENCES impressions(id) ON DELETE CASCADE, profile_id TEXT NOT NULL, article_id TEXT NOT NULL, event_type TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO event_id_registry(event_id, event_kind, impression_id, profile_id, article_id, event_type) SELECT event_id, 'interaction', impression_id, profile_id, article_id, event_type FROM events")
        db.execute("INSERT OR IGNORE INTO event_id_registry(event_id, event_kind, impression_id, profile_id, article_id, event_type) SELECT event_id, 'feedback', impression_id, profile_id, article_id, event_type FROM feedback_events")
        db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (3, ?)", (datetime.now(timezone.utc).isoformat(),))
        current = 3
    if current < 4:
        orphan = db.execute(
            "SELECT 1 FROM clicks c WHERE NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.profile_id) "
            "UNION ALL SELECT 1 FROM impressions i WHERE NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=i.profile_id) "
            "UNION ALL SELECT 1 FROM public_sessions s WHERE NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=s.profile_id) LIMIT 1"
        ).fetchone()
        if orphan:
            raise RuntimeError("Orphaned reader rows exist; review them before the profile-guard migration")
        db.execute("CREATE TRIGGER IF NOT EXISTS clicks_profile_insert_guard BEFORE INSERT ON clicks WHEN NOT EXISTS (SELECT 1 FROM profiles WHERE id=NEW.profile_id) BEGIN SELECT RAISE(ABORT, 'profile does not exist'); END")
        db.execute("CREATE TRIGGER IF NOT EXISTS clicks_profile_update_guard BEFORE UPDATE OF profile_id ON clicks WHEN NOT EXISTS (SELECT 1 FROM profiles WHERE id=NEW.profile_id) BEGIN SELECT RAISE(ABORT, 'profile does not exist'); END")
        db.execute("CREATE TRIGGER IF NOT EXISTS impressions_profile_insert_guard BEFORE INSERT ON impressions WHEN NOT EXISTS (SELECT 1 FROM profiles WHERE id=NEW.profile_id) BEGIN SELECT RAISE(ABORT, 'profile does not exist'); END")
        db.execute("CREATE TRIGGER IF NOT EXISTS impressions_profile_update_guard BEFORE UPDATE OF profile_id ON impressions WHEN NOT EXISTS (SELECT 1 FROM profiles WHERE id=NEW.profile_id) BEGIN SELECT RAISE(ABORT, 'profile does not exist'); END")
        db.execute("CREATE TRIGGER IF NOT EXISTS sessions_profile_insert_guard BEFORE INSERT ON public_sessions WHEN NOT EXISTS (SELECT 1 FROM profiles WHERE id=NEW.profile_id) BEGIN SELECT RAISE(ABORT, 'profile does not exist'); END")
        db.execute("CREATE TRIGGER IF NOT EXISTS sessions_profile_update_guard BEFORE UPDATE OF profile_id ON public_sessions WHEN NOT EXISTS (SELECT 1 FROM profiles WHERE id=NEW.profile_id) BEGIN SELECT RAISE(ABORT, 'profile does not exist'); END")
        db.execute("CREATE TRIGGER IF NOT EXISTS profiles_cleanup AFTER DELETE ON profiles BEGIN DELETE FROM clicks WHERE profile_id=OLD.id; DELETE FROM impressions WHERE profile_id=OLD.id; DELETE FROM public_sessions WHERE profile_id=OLD.id; END")
        db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (4, ?)", (datetime.now(timezone.utc).isoformat(),))
        current = 4
    if current < 5:
        db.execute("CREATE TABLE IF NOT EXISTS collection_leases (name TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at TEXT NOT NULL)")
        db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (5, ?)", (datetime.now(timezone.utc).isoformat(),))
        current = 5
    if current < 6:
        for statement in ACCOUNT_SCHEMA:
            db.execute(statement)
        db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (6, ?)", (datetime.now(timezone.utc).isoformat(),))
        current = 6
    if current < 7:
        for statement in PASSWORD_SCHEMA:
            db.execute(statement)
        db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (7, ?)", (datetime.now(timezone.utc).isoformat(),))
        current = 7
    return current


def initialize_db() -> None:
    with connect(write=True) as db:
        config = storage.DatabaseConfig.from_env(DB_PATH)
        if config.backend == "postgresql":
            migrate_postgresql(db)
        else:
            _apply_sqlite_migrations(db)
        if not PUBLIC_DEMO_MODE and db.execute("SELECT 1 FROM oauth_accounts LIMIT 1").fetchone():
            raise RuntimeError("Use public-reader isolation for a database containing authenticated accounts")
        profiles = [
            ("technology", "Technology reader", "Starts with technology headlines; story interactions shape the feed"),
            ("sports", "Sports reader", "Starts with sports headlines; story interactions shape the feed"),
            ("new", "New reader", "Starts with general headlines and no interaction history"),
        ]
        db.executemany("INSERT INTO profiles VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING", profiles)
        db.executemany("UPDATE profiles SET description=? WHERE id=?", [(item[2], item[0]) for item in profiles])
        seed_state = db.execute("SELECT value FROM app_state WHERE key='demo_history_seeded'").fetchone()
        if seed_state is None:
            seeded = db.execute("SELECT COUNT(*) FROM clicks WHERE profile_id IN ('technology','sports') AND event_type='seed'").fetchone()[0]
            if not seeded:
                now = datetime.now(timezone.utc).isoformat()
                db.executemany("INSERT INTO clicks(profile_id, article_id, clicked_at, event_type) VALUES (?, ?, ?, 'seed')", [
                    ("technology", item, now) for item in ("tech-01", "tech-02", "tech-03")
                ] + [
                    ("sports", item, now) for item in ("sports-01", "sports-02", "sports-03")
                ])
            db.execute("INSERT INTO app_state(key, value) VALUES ('demo_history_seeded', '1')")


def _delete_profile_data(db, profile_id: str) -> int:
    deleted = db.execute("DELETE FROM clicks WHERE profile_id=?", (profile_id,)).rowcount
    deleted += db.execute("DELETE FROM impressions WHERE profile_id=?", (profile_id,)).rowcount
    db.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
    return deleted


def _expire_public_sessions(db, now: str) -> None:
    db.execute("DELETE FROM oauth_sessions WHERE expires_at<=?", (now,))
    db.execute("DELETE FROM oauth_flows WHERE expires_at<=?", (now,))
    expired = db.execute("SELECT session_hash, profile_id FROM public_sessions WHERE expires_at<=?", (now,)).fetchall()
    for session in expired:
        _delete_profile_data(db, session["profile_id"])
        db.execute("DELETE FROM public_sessions WHERE session_hash=?", (session["session_hash"],))
    if expired:
        expired_profiles = {session["profile_id"] for session in expired}
        with feed_snapshot_lock:
            for snapshot_id, (_, snapshot) in list(feed_snapshots.items()):
                if snapshot.get("metadata", {}).get("profile_id") in expired_profiles:
                    del feed_snapshots[snapshot_id]


def _cleanup_expired_public_sessions_if_due() -> None:
    global last_public_session_cleanup
    now_monotonic = time.monotonic()
    if now_monotonic - last_public_session_cleanup < 600:
        return
    with public_session_cleanup_lock:
        if now_monotonic - last_public_session_cleanup < 600:
            return
        now = datetime.now(timezone.utc).isoformat()
        with connect(write=True) as db:
            _expire_public_sessions(db, now)
        last_public_session_cleanup = now_monotonic


def _scheduled_collection_status() -> list[dict]:
    output = []
    for category in COLLECTION_CATEGORIES:
        try:
            cached = read_collected_headlines(DB_PATH, category)
        except (OSError, ValueError):
            cached = {"articles": [], "status": "unavailable", "cached_at": None, "last_success": None}
        output.append({"category": category, "status": cached["status"], "article_count": len(cached["articles"]),
                       "cached_at": cached["cached_at"], "last_success": cached["last_success"]})
    return output


@app.middleware("http")
async def record_request(request: Request, call_next):
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        elapsed = (time.perf_counter() - started) * 1000
        with metrics_lock:
            latencies.append(elapsed)
            _append_bounded_request_log({"time": datetime.now(timezone.utc).isoformat(), "path": request.url.path,
                                         "status_code": status_code, "latency_ms": round(elapsed, 3)})


class ClickRequest(BaseModel):
    profile_id: str


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=160)
    profile_id: str = Field(default="new", min_length=1, max_length=50)
    country: str = Field(default="", max_length=2)
    timespan: Literal["24h", "7d"] = "24h"
    refresh: bool = False


class EventRequest(BaseModel):
    event_id: UUID
    impression_id: UUID
    profile_id: str
    article_id: str
    event_type: Literal["preview_open", "publisher_click", "save", "unsave", "hide", "unhide"]


class ExposureRequest(BaseModel):
    event_id: UUID
    impression_id: UUID
    profile_id: str
    article_id: str


@app.get("/api/health")
def health():
    if PRODUCTION_MODE or account_auth.accounts_enabled():
        return {"status": "ok"}
    model = get_ranker_status()
    return {
        "status": "ok",
        "model_loaded": model["status"] == "loaded",
        "model": model,
        "live_ranker_enabled": False,
        "current_ranking_strategy": "provider_order_or_deterministic_heuristic",
        "live_qualification_status": "not_qualified",
        "shadow_evaluation": _shadow_status(),
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
    }


def _shadow_status() -> dict:
    if not SHADOW_ENABLED:
        return {"status": "disabled", "local_only": True}
    if not LIGHTWEIGHT_LIVE_QUALIFIED:
        return {"status": "unavailable", "local_only": True,
                "reason": "live_feature_and_artifact_compatibility_not_qualified",
                "feature_contract_version": LIGHTWEIGHT_CONTRACT_VERSION}
    return {"status": "unavailable", "local_only": True, "reason": "shadow_runner_not_configured"}


@app.get("/api/shadow-status")
def shadow_status(request: Request):
    host = request.client.host if request.client else ""
    if PUBLIC_DEMO_MODE or PRODUCTION_MODE or host not in {"127.0.0.1", "::1", "testclient"}:
        raise HTTPException(status_code=404, detail="Not found")
    return _shadow_status()


@app.get("/api/ready")
def readiness():
    try:
        validate_runtime_config()
        with connect() as db:
            db.execute("SELECT 1").fetchone()
            versions = [row[0] for row in db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
            expected_versions = list(range(1, EXPECTED_SCHEMA_VERSION + 1))
            if versions != expected_versions:
                schema_version = versions[-1] if versions else 0
                raise RuntimeError(f"Database schema history {versions} does not match expected version {EXPECTED_SCHEMA_VERSION}")
            schema_version = versions[-1]
    except Exception as error:
        raise HTTPException(status_code=503, detail="API storage or runtime configuration is not ready") from error
    backend = storage.DatabaseConfig.from_env(DB_PATH).backend
    return {"status": "ready", "database": backend, "schema_version": schema_version,
            "expected_schema_version": EXPECTED_SCHEMA_VERSION, "public_demo": PUBLIC_DEMO_MODE}


@app.post("/api/session")
def create_public_session(request: Request, response: Response):
    if not PUBLIC_DEMO_MODE:
        return {"mode": "local_demo"}
    try:
        validate_runtime_config()
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail="Public demo session configuration is unavailable") from error
    current = current_public_session(request)
    privacy = {"private_studio": True} if PRODUCTION_MODE or account_auth.accounts_enabled() else {}
    if current:
        response.headers["Cache-Control"] = "private, no-store"
        with connect() as db:
            profile = db.execute("SELECT id, name, description FROM profiles WHERE id=?", (current["profile_id"],)).fetchone()
        if profile is None:
            raise HTTPException(status_code=401, detail="Reader session is no longer available")
        return {"mode": "public_demo", "profile": dict(profile), "expires_at": current["expires_at"], **privacy}

    retry_after = _rate_limit_retry_after(("session", _client_key(request)), SESSION_CREATIONS_PER_MINUTE)
    if retry_after is not None:
        raise HTTPException(status_code=429, detail="Too many session creation requests",
                            headers={"Retry-After": str(retry_after)})

    token = issue_session(SESSION_SECRET, ttl_seconds=SESSION_TTL_SECONDS)
    session = verify_session(token, SESSION_SECRET)
    profile_id = f"guest-{session['profile_id']}"
    expires_at = datetime.fromtimestamp(session["expires_at"], timezone.utc).isoformat()
    session_hash = hashlib.sha256(session["session_id"].encode("ascii")).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    with connect(write=True) as db:
        _expire_public_sessions(db, now)
        db.execute("INSERT INTO profiles(id, name, description) VALUES (?, ?, ?)",
                   (profile_id, "Private demo reader", "This browser session has an isolated local demo history"))
        db.execute("INSERT INTO public_sessions(session_hash, profile_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
                   (session_hash, profile_id, expires_at, now))
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_TTL_SECONDS, expires=SESSION_TTL_SECONDS,
                        httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE, path="/api")
    response.headers["Cache-Control"] = "private, no-store"
    return {"mode": "public_demo", "profile": {"id": profile_id, "name": "Private demo reader",
            "description": "This browser session has an isolated local demo history"}, "expires_at": session["expires_at"], **privacy}


@app.get("/api/profiles")
def profiles(request: Request = None):
    if PUBLIC_DEMO_MODE:
        if request is None:
            raise HTTPException(status_code=401, detail="A valid reader session is required")
        session = current_public_session(request)
        if not session:
            raise HTTPException(status_code=401, detail="A valid reader session is required")
        with connect() as db:
            row = db.execute("SELECT id, name, description, (SELECT COUNT(*) FROM clicks c WHERE c.profile_id=p.id) + (SELECT COUNT(*) FROM events e WHERE e.profile_id=p.id) AS history_count FROM profiles p WHERE p.id=?", (session["profile_id"],)).fetchone()
        return [dict(row)] if row else []
    with connect() as db:
        rows = db.execute("SELECT p.id, p.name, p.description, (SELECT COUNT(*) FROM clicks c WHERE c.profile_id=p.id) + (SELECT COUNT(*) FROM events e WHERE e.profile_id=p.id) AS history_count FROM profiles p ORDER BY CASE p.id WHEN 'technology' THEN 1 WHEN 'sports' THEN 2 ELSE 3 END").fetchall()
    return [dict(row) for row in rows]


@app.get("/api/feed")
def feed(
    profile_id: str = "technology",
    tab: Annotated[str, Query(pattern="^(for-you|trending)$")] = "for-you",
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
    category: Annotated[str, Query(pattern="^(personalized|all|world|business|technology|science|health|sports|entertainment)$")] = "personalized",
    refresh: bool = False,
    preferred_topics: str = "",
    hidden_ids: str = "",
    cursor: str = "",
    country: str = "",
    muted_publishers: Annotated[list[str], Query()] = [],
    muted_title_phrases: Annotated[list[str], Query()] = [],
    category_spread: Annotated[str, Query(pattern="^(focused|balanced|broad)$")] = "focused",
    request: Request = None,
):
    if request is not None:
        authorize_profile(request, profile_id)
    elif PUBLIC_DEMO_MODE:
        raise HTTPException(status_code=401, detail="A valid reader session is required")
    country = country.upper()
    if tab == "trending":
        category_spread = "focused"
    if country and country not in COUNTRIES:
        raise HTTPException(status_code=400, detail="Unsupported country selection")
    muted_publishers = _normalize_mute_terms(muted_publishers)
    muted_title_phrases = _normalize_mute_terms(muted_title_phrases)
    with connect() as db:
        profile = db.execute("SELECT id FROM profiles WHERE id=?", (profile_id,)).fetchone()
        if profile is None:
            raise HTTPException(status_code=404, detail="Profile not found")
        legacy_rows = db.execute("SELECT article_id, article_data, clicked_at AS happened_at FROM clicks WHERE profile_id=? ORDER BY id DESC LIMIT 100", (profile_id,)).fetchall()
        event_rows = db.execute("SELECT e.article_id, e.article_data, e.created_at AS happened_at FROM events e JOIN impressions i ON i.id=e.impression_id WHERE e.profile_id=? AND e.event_type IN ('preview_open', 'publisher_click') AND i.surface IN ('for_you', 'headlines') ORDER BY e.created_at DESC LIMIT 100", (profile_id,)).fetchall()
        rows = sorted([*legacy_rows, *event_rows], key=lambda row: row["happened_at"], reverse=True)[:100]

    excluded_ids = {article_id.strip() for article_id in hidden_ids.split(",")[:100] if article_id.strip()}
    if cursor:
        try:
            snapshot_id, raw_offset, raw_provider_page = cursor.split(":")
            if len(snapshot_id) != 32 or any(char not in "0123456789abcdef" for char in snapshot_id):
                raise ValueError
            offset = int(raw_offset)
            provider_page = int(raw_provider_page)
            if offset < 0 or provider_page < 0 or provider_page > 100:
                raise ValueError
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Invalid feed cursor") from error
        snapshot = _get_feed_snapshot(snapshot_id, profile_id)
        metadata = snapshot["metadata"]
        if (
            metadata["tab"], metadata["category"], metadata.get("country", ""),
            metadata.get("muted_publishers", []), metadata.get("muted_title_phrases", []),
            metadata.get("category_spread", "focused"),
        ) != (tab, category, country, muted_publishers, muted_title_phrases, category_spread):
            raise HTTPException(status_code=400, detail="Feed filters changed; refresh to start a new feed.")
        selected_topics = metadata["preferred_topics"]
        with snapshot["page_lock"]:
            if provider_page and offset >= len(snapshot["articles"]):
                if provider_page != snapshot["next_gnews_page"]:
                    raise HTTPException(status_code=400, detail="Invalid feed cursor")
                try:
                    more_articles, provider_has_more = fetch_gnews_page(
                        snapshot["news_category"], provider_page, snapshot["country"]
                    )
                except Exception as error:
                    raise HTTPException(status_code=502, detail="The news provider could not load another page. Try again.") from error
                known_ids = {article["id"] for article in snapshot["articles"]}
                more_articles, muted_count = _filter_muted_articles(
                    more_articles, metadata["muted_publishers"], metadata["muted_title_phrases"]
                )
                metadata["muted_story_count"] += muted_count
                more_articles = _mark_previously_exposed(more_articles, profile_id, snapshot["snapshot_started_at"])
                new_articles = [article for article in more_articles if article["id"] not in known_ids]
                if new_articles:
                    if snapshot["is_live"]:
                        _remember_live_articles(new_articles)
                    context = snapshot["ranking_context"]
                    ranked_new_articles = rank_articles(
                        new_articles,
                        context["history"],
                        len(new_articles),
                        trending=context["trending"],
                        history_articles=context["history_articles"],
                        preserve_source_order=context["preserve_source_order"],
                        use_ranker=context["use_ranker"],
                        preferred_categories=context["preferred_categories"],
                    )
                    ranked_new_articles = _apply_category_spread(ranked_new_articles, metadata["category_spread"])
                    snapshot["articles"].extend(ranked_new_articles)
                next_provider_page = provider_page + 1
                snapshot["next_gnews_page"] = next_provider_page if provider_has_more and can_fetch_gnews_page(next_provider_page) else 0
            stories, next_cursor, has_more = _feed_snapshot_page(
                snapshot_id, snapshot, offset, limit, excluded_ids, snapshot["next_gnews_page"]
            )
    else:
        if category == "personalized":
            news_category = "general" if tab == "trending" or profile_id == "new" else profile_id
        else:
            news_category = "general" if category == "all" else category
        candidates, state = fetch_headlines(news_category, country=country, force_refresh=refresh)
        scheduled_cache = None
        if not candidates and not country:
            scheduled_cache = read_collected_headlines(DB_PATH, news_category)
            if scheduled_cache["articles"]:
                candidates = scheduled_cache["articles"]
                state = "scheduled_cache"
        if candidates:
            source_mode = "live_cached" if state in {"stale", "scheduled_cache"} else "live"
            providers = list(dict.fromkeys(item.get("provider_name", "News provider") for item in candidates))
            provider_label = ", ".join(providers)
            category_label = "headlines across topics" if category == "all" else f"{news_category} headlines"
            if state == "scheduled_cache" and scheduled_cache:
                freshness = "fresh" if scheduled_cache["status"] == "fresh" else "stale"
                source_message = (f"Live sources are unavailable; showing {freshness} scheduled GDELT headlines last collected "
                                 f"{scheduled_cache['cached_at']}. Cached headlines may be older than the current news cycle.")
            elif country:
                source_message = (
                    f"Country-focused headlines for {COUNTRIES[country][0]} from {provider_label}. "
                    "English-language results may include coverage about the country as well as publishers located there."
                )
            elif tab == "trending" and providers == ["GNews"]:
                source_message = "GNews headlines use Google News rankings; this view is not ranked by NewsRank reader clicks."
            elif tab == "trending" and "GNews" in providers:
                source_message = f"Live headlines from {provider_label}. GNews headlines follow Google News ordering; this is not NewsRank reader-click popularity."
            elif tab == "trending":
                source_message = f"Live headlines from {provider_label}. This view is not ranked by NewsRank reader clicks."
            else:
                source_message = f"Live {category_label} from {provider_label}. Preview openings and publisher clicks update this local profile's ranking."
            if source_mode == "live_cached" and state != "scheduled_cache":
                if country:
                    source_message = f"Live sources are temporarily unavailable; showing cached country-focused headlines for {COUNTRIES[country][0]} from {provider_label}."
                else:
                    source_message = f"Live sources are temporarily unavailable; showing the last cached headlines from {provider_label}."
        else:
            if country:
                candidates = []
                source_mode = "unavailable"
                source_message = f"No live headlines are available for {COUNTRIES[country][0]} right now. Unfiltered sample stories are not shown."
            else:
                candidates = ARTICLES if news_category == "general" else [
                    article for article in ARTICLES if article.get("category", "").lower() == news_category
                ]
                source_mode = "demo" if state == "demo" else "unavailable"
            if not country and state == "unavailable":
                source_message = "Live news sources are unavailable; showing the original sample stories."
            elif not country:
                source_message = "Showing original sample stories. GDELT is enabled by default; add news provider keys or RSS feed URLs to your local .env for more sources."

        snapshot_started_at = datetime.now(timezone.utc).isoformat()
        gnews_first_page_count = sum(item.get("provider_name") == "GNews" for item in candidates)
        candidates, muted_story_count = _filter_muted_articles(candidates, muted_publishers, muted_title_phrases)
        candidates = _mark_previously_exposed(candidates, profile_id, snapshot_started_at)
        allowed_topics = {"world", "business", "technology", "science", "health", "sports", "entertainment"}
        selected_topics = {topic.strip().lower() for topic in preferred_topics.split(",") if topic.strip().lower() in allowed_topics}
        candidate_count = len(candidates)
        candidates = [item for item in candidates if item.get("id") not in excluded_ids]
        excluded_story_count = candidate_count - len(candidates)

        history_articles = []
        for row in rows:
            live_item = _live_article(row["article_id"])
            if live_item:
                history_articles.append(live_item)
                continue
            if row["article_data"]:
                try:
                    item = json.loads(row["article_data"])
                    if isinstance(item, dict) and item.get("id"):
                        history_articles.append(item)
                        continue
                except json.JSONDecodeError:
                    pass
            item = article_by_id.get(row["article_id"])
            if item:
                history_articles.append(item)
        history = [item["id"] for item in history_articles]

        is_live = source_mode in {"live", "live_cached"}
        if is_live:
            _remember_live_articles(candidates)
        should_use_ranker = not is_live and bool(history) and tab != "trending"
        ranked_stories = rank_articles(
            candidates,
            history,
            len(candidates),
            trending=tab == "trending",
            history_articles=history_articles,
            preserve_source_order=is_live and (tab == "trending" or not history),
            use_ranker=not is_live,
            preferred_categories=selected_topics,
        )
        ranked_stories = _apply_category_spread(ranked_stories, category_spread)
        model_status = get_ranker_status() if should_use_ranker else None
        if is_live and selected_topics and not history:
            ranking_mode = "topic_preference"
        elif is_live and not selected_topics and (tab == "trending" or not history):
            ranking_mode = "provider_order"
        elif is_live:
            ranking_mode = "content_heuristic"
        elif should_use_ranker and model_status["status"] == "loaded":
            ranking_mode = "lightgbm_demo"
        elif history and tab != "trending":
            ranking_mode = "content_heuristic"
        else:
            ranking_mode = "sample_popularity"
        ranker_fallback = bool(should_use_ranker and model_status["status"] != "loaded")
        fallback_reason = None
        if is_live and tab != "trending" and history:
            fallback_reason = "live_domain_qualification_required"
        elif ranker_fallback:
            fallback_reason = model_status["reason"]

        history_count = len(rows)
        fallback = not history or tab == "trending"
        metadata = {
            "profile_id": profile_id,
            "surface": "headlines" if tab == "trending" else "for_you",
            "tab": tab,
            "category": category,
            "history_count": history_count,
            "fallback": fallback,
            "source_mode": source_mode,
            "source_message": source_message,
            "ranking_mode": ranking_mode,
            "ranker_fallback": ranker_fallback,
            "ranking_fallback_reason": fallback_reason,
            "feature_contract_version": FEATURE_CONTRACT_VERSION,
            "preferred_topics": sorted(selected_topics),
            "topic_preference_boost": TOPIC_PREFERENCE_BOOST if selected_topics else 0.0,
            "excluded_story_count": excluded_story_count,
            "muted_publishers": muted_publishers,
            "muted_title_phrases": muted_title_phrases,
            "muted_story_count": muted_story_count,
            "category_spread": category_spread,
            "related_coverage_note": RELATED_COVERAGE_NOTE,
            "country": country,
        }
        next_gnews_page = 2 if gnews_first_page_count >= 10 and can_fetch_gnews_page(2) else 0
        snapshot_id = _store_feed_snapshot(ranked_stories, metadata, {
            "news_category": news_category,
            "country": country,
            "snapshot_started_at": snapshot_started_at,
            "next_gnews_page": next_gnews_page,
            "is_live": is_live,
            "ranking_context": {
                "history": history,
                "history_articles": history_articles,
                "trending": tab == "trending",
                "preserve_source_order": is_live and (tab == "trending" or not history),
                "use_ranker": not is_live,
                "preferred_categories": selected_topics,
            },
        })
        snapshot = feed_snapshots[snapshot_id][1]
        stories, next_cursor, has_more = _feed_snapshot_page(snapshot_id, snapshot, 0, limit, excluded_ids, next_gnews_page)

    stories = _attach_related_ids(stories)
    metadata = snapshot["metadata"]
    impression_id = str(uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    if request is not None:
        authorize_profile(request, profile_id)
    with connect(write=True) as db:
        _lock_profile_for_write(db, profile_id)
        db.execute("INSERT INTO impressions(id, profile_id, created_at, source_mode, ranking_mode, surface) VALUES (?, ?, ?, ?, ?, ?)",
                   (impression_id, profile_id, created_at, metadata["source_mode"], metadata["ranking_mode"], metadata["surface"]))
        db.executemany(
            "INSERT INTO impression_items(impression_id, article_id, position, article_data, publisher_link_available) VALUES (?, ?, ?, ?, ?)",
            [(impression_id, item["id"], position,
              json.dumps(_stored_article(item)),
              int(bool(item.get("url"))))
             for position, item in enumerate(stories, start=1)],
        )
    return {
        "impression_id": impression_id,
        "served_at": created_at,
        **metadata,
        "articles": stories,
        "has_more": has_more,
        "next_cursor": next_cursor,
    }


@app.post("/api/search")
def search(payload: SearchRequest, request: Request = None):
    if request is not None:
        authorize_profile(request, payload.profile_id)
    elif PUBLIC_DEMO_MODE:
        raise HTTPException(status_code=401, detail="A valid reader session is required")
    try:
        query = normalize_search_query(payload.query)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Enter a search query containing words.") from error
    country = payload.country.upper()
    if country and country not in COUNTRIES:
        raise HTTPException(status_code=400, detail="Unsupported country selection")

    with connect() as db:
        profile = db.execute("SELECT id FROM profiles WHERE id=?", (payload.profile_id,)).fetchone()
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")

    try:
        articles, state, provider = fetch_search_headlines(
            query,
            country=country,
            timespan=payload.timespan,
            force_refresh=payload.refresh,
        )
    except Exception as error:
        # Keep provider details and user search text out of API errors.
        raise HTTPException(status_code=502, detail="News search is temporarily unavailable.") from error
    articles = _attach_related_ids(articles)

    source_mode = "live_cached" if state == "stale" else state
    if source_mode == "live_cached":
        source_message = f"Search sources are temporarily unavailable; showing cached headlines from {provider}."
    elif source_mode == "unavailable":
        source_message = "Connected search sources are temporarily unavailable. Try again later."
    elif not articles:
        source_message = f"No matching headlines were found by {provider or 'the available news source'} in this time range."
    elif provider == "GDELT":
        source_message = "Search results from GDELT. Dates shown are first-seen timestamps."
    elif provider == "GNews":
        source_message = "Search results from GNews. Its free plan can delay new stories by up to 12 hours. Dates are publisher-reported."
    elif provider == "FreeNewsApi.io":
        source_message = "Search results from FreeNewsApi.io, matched on titles only. Dates are publisher-reported."
    else:
        source_message = "Search results from a connected news source. Publisher dates are shown."

    impression_id = str(uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    with connect(write=True) as db:
        _lock_profile_for_write(db, payload.profile_id)
        db.execute(
            "INSERT INTO impressions(id, profile_id, created_at, source_mode, ranking_mode, surface) VALUES (?, ?, ?, ?, ?, ?)",
            (impression_id, payload.profile_id, created_at, source_mode, f"{(provider or 'search').lower().replace('.', '').replace(' ', '_')}_search", "search"),
        )
        db.executemany(
            "INSERT INTO impression_items(impression_id, article_id, position, article_data, publisher_link_available) VALUES (?, ?, ?, ?, ?)",
            [(impression_id, item["id"], position, json.dumps(_stored_article(item)), int(bool(item.get("url"))))
             for position, item in enumerate(articles, start=1)],
        )

    return {
        "impression_id": impression_id,
        "served_at": created_at,
        "profile_id": payload.profile_id,
        "surface": "search",
        "source_mode": source_mode,
        "source_provider": provider,
        "source_message": source_message,
        "related_coverage_note": RELATED_COVERAGE_NOTE,
        "country": country,
        "timespan": payload.timespan,
        "articles": articles,
    }


@app.post("/api/events")
def record_event(payload: EventRequest, request: Request = None):
    if request is not None:
        authorize_profile(request, payload.profile_id)
    elif PUBLIC_DEMO_MODE:
        raise HTTPException(status_code=401, detail="A valid reader session is required")
    event_id, impression_id = str(payload.event_id), str(payload.impression_id)
    feedback_types = {"save", "unsave", "hide", "unhide"}
    with connect(write=True) as db:
        lock_suffix = " FOR UPDATE OF i" if db.backend == "postgresql" else ""
        if payload.event_type in feedback_types:
            item = db.execute(
                "SELECT 1 FROM impression_items ii JOIN impressions i ON i.id=ii.impression_id WHERE ii.impression_id=? AND ii.article_id=? AND i.profile_id=?" + lock_suffix,
                (impression_id, payload.article_id, payload.profile_id),
            ).fetchone()
            if not item:
                raise HTTPException(status_code=404, detail="Article is not part of this profile's impression")
            duplicate = _claim_event_id(db, event_id, "feedback", impression_id, payload.profile_id, payload.article_id, payload.event_type)
            if duplicate:
                return {"ok": True, "duplicate": True, "event_id": event_id, "event_type": payload.event_type}
            inserted = db.execute(
                "INSERT INTO feedback_events(event_id, impression_id, profile_id, article_id, event_type, created_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (event_id, impression_id, payload.profile_id, payload.article_id, payload.event_type,
                 datetime.now(timezone.utc).isoformat()),
            )
            if inserted.rowcount != 1:
                raise HTTPException(status_code=409, detail="Event ID was already used for a different interaction")
            return {"ok": True, "duplicate": False, "event_id": event_id, "event_type": payload.event_type}
        item = db.execute(
            "SELECT ii.article_data, ii.publisher_link_available FROM impression_items ii JOIN impressions i ON i.id=ii.impression_id WHERE ii.impression_id=? AND ii.article_id=? AND i.profile_id=?" + lock_suffix,
            (impression_id, payload.article_id, payload.profile_id),
        ).fetchone()
        if not item:
            raise HTTPException(status_code=404, detail="Article is not part of this profile's impression")
        if payload.event_type == "publisher_click" and not item["publisher_link_available"]:
            raise HTTPException(status_code=409, detail="This demo story has no publisher link")
        profile = db.execute("SELECT id FROM profiles WHERE id=?", (payload.profile_id,)).fetchone()
        if not profile:
            raise HTTPException(status_code=404, detail="Profile not found")
        duplicate = _claim_event_id(db, event_id, "interaction", impression_id, payload.profile_id, payload.article_id, payload.event_type)
        if duplicate:
            return {"ok": True, "duplicate": True, "event_id": event_id}
        inserted = db.execute(
            "INSERT INTO events(event_id, impression_id, profile_id, article_id, event_type, created_at, article_data) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (event_id, impression_id, payload.profile_id, payload.article_id, payload.event_type,
             datetime.now(timezone.utc).isoformat(), item["article_data"]),
        )
        if inserted.rowcount != 1:
            raise HTTPException(status_code=409, detail="Event ID was already used for a different interaction")
    return {"ok": True, "duplicate": False, "event_id": event_id}


def _claim_event_id(db, event_id: str, event_kind: str, impression_id: str, profile_id: str, article_id: str, event_type: str) -> bool:
    """Atomically claim an interaction ID and report an exact retry as duplicate."""
    inserted = db.execute(
        "INSERT INTO event_id_registry(event_id, event_kind, impression_id, profile_id, article_id, event_type) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        (event_id, event_kind, impression_id, profile_id, article_id, event_type),
    )
    if inserted.rowcount == 1:
        return False
    previous = db.execute(
        "SELECT event_kind, impression_id, profile_id, article_id, event_type FROM event_id_registry WHERE event_id=?",
        (event_id,),
    ).fetchone()
    if previous and (previous["event_kind"], previous["impression_id"], previous["profile_id"], previous["article_id"], previous["event_type"]) == (event_kind, impression_id, profile_id, article_id, event_type):
        return True
    raise HTTPException(status_code=409, detail="Event ID was already used for a different interaction")


@app.post("/api/exposures")
def record_exposure(payload: ExposureRequest, request: Request = None):
    """Record one viewport exposure per article in a feed impression."""
    if request is not None:
        authorize_profile(request, payload.profile_id)
    elif PUBLIC_DEMO_MODE:
        raise HTTPException(status_code=401, detail="A valid reader session is required")
    impression_id = str(payload.impression_id)
    with connect(write=True) as db:
        item = db.execute(
            "SELECT 1 FROM impression_items ii JOIN impressions i ON i.id=ii.impression_id WHERE ii.impression_id=? AND ii.article_id=? AND i.profile_id=?" + (" FOR UPDATE OF i" if db.backend == "postgresql" else ""),
            (impression_id, payload.article_id, payload.profile_id),
        ).fetchone()
        if not item:
            raise HTTPException(status_code=404, detail="Article is not part of this profile's impression")
        used_event_id = db.execute(
            "SELECT impression_id, article_id, profile_id FROM exposures WHERE event_id=?",
            (str(payload.event_id),),
        ).fetchone()
        if used_event_id and (used_event_id["impression_id"], used_event_id["article_id"], used_event_id["profile_id"]) != (impression_id, payload.article_id, payload.profile_id):
            raise HTTPException(status_code=409, detail="Exposure ID was already used for a different story")
        previous = db.execute(
            "SELECT event_id FROM exposures WHERE impression_id=? AND article_id=?",
            (impression_id, payload.article_id),
        ).fetchone()
        if previous:
            return {"ok": True, "duplicate": True, "event_id": previous["event_id"]}
        inserted = db.execute(
            "INSERT INTO exposures(impression_id, article_id, event_id, profile_id, created_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (impression_id, payload.article_id, str(payload.event_id), payload.profile_id,
             datetime.now(timezone.utc).isoformat()),
        )
        if inserted.rowcount == 0:
            previous = db.execute(
                "SELECT event_id FROM exposures WHERE impression_id=? AND article_id=?",
                (impression_id, payload.article_id),
            ).fetchone()
            if previous:
                return {"ok": True, "duplicate": True, "event_id": previous["event_id"]}
            raise HTTPException(status_code=409, detail="Exposure ID was already used for a different story")
    return {"ok": True, "duplicate": False, "event_id": str(payload.event_id)}


@app.get("/api/history")
def interaction_history(profile_id: str = Query(...), request: Request = None):
    if request is not None:
        authorize_profile(request, profile_id)
    elif PUBLIC_DEMO_MODE:
        raise HTTPException(status_code=401, detail="A valid reader session is required")
    with connect() as db:
        if db.execute("SELECT 1 FROM profiles WHERE id=?", (profile_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Profile not found")
        legacy_rows = db.execute(
            "SELECT article_id, article_data, clicked_at AS happened_at, event_type, NULL AS impression_id FROM clicks WHERE profile_id=?",
            (profile_id,),
        ).fetchall()
        event_rows = db.execute(
            "SELECT article_id, article_data, created_at AS happened_at, event_type, impression_id FROM events WHERE profile_id=?",
            (profile_id,),
        ).fetchall()
    rows = sorted([*legacy_rows, *event_rows], key=lambda row: row["happened_at"], reverse=True)[:100]
    entries = []
    for row in rows:
        try:
            article = json.loads(row["article_data"] or "{}")
        except json.JSONDecodeError:
            article = {}
        if not isinstance(article, dict) or not article.get("id"):
            article = _live_article(row["article_id"]) or article_by_id.get(row["article_id"]) or {}
        entries.append({
            "article": _stored_article(article),
            "event_type": row["event_type"],
            "happened_at": row["happened_at"],
            "impression_id": row["impression_id"],
        })
    return {"profile_id": profile_id, "entries": entries}


@app.delete("/api/history")
def clear_interaction_history(profile_id: str = Query(...), request: Request = None):
    if request is not None:
        authorize_profile(request, profile_id)
    elif PUBLIC_DEMO_MODE:
        raise HTTPException(status_code=401, detail="A valid reader session is required")
    with connect(write=True) as db:
        _lock_profile_for_write(db, profile_id)
        deleted_events = db.execute("DELETE FROM events WHERE profile_id=?", (profile_id,)).rowcount
        deleted_feedback = db.execute("DELETE FROM feedback_events WHERE profile_id=?", (profile_id,)).rowcount
        deleted_legacy = db.execute("DELETE FROM clicks WHERE profile_id=?", (profile_id,)).rowcount
        deleted_exposures = db.execute("DELETE FROM exposures WHERE profile_id=?", (profile_id,)).rowcount
        db.execute("DELETE FROM impressions WHERE profile_id=?", (profile_id,))
    with feed_snapshot_lock:
        for snapshot_id, (_, snapshot) in list(feed_snapshots.items()):
            if snapshot.get("metadata", {}).get("profile_id") == profile_id:
                del feed_snapshots[snapshot_id]
    return {"ok": True, "deleted": deleted_events + deleted_feedback + deleted_legacy + deleted_exposures}


@app.post("/api/articles/{article_id}/click")
def click(article_id: str, payload: ClickRequest, request: Request = None):
    if request is not None:
        authorize_profile(request, payload.profile_id)
    elif PUBLIC_DEMO_MODE:
        raise HTTPException(status_code=401, detail="A valid reader session is required")
    article = article_by_id.get(article_id) or _live_article(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    history_item = {key: article[key] for key in ("id", "title", "category") if key in article}
    with connect(write=True) as db:
        _lock_profile_for_write(db, payload.profile_id)
        db.execute(
            "INSERT INTO clicks(profile_id, article_id, clicked_at, article_data, event_type) VALUES (?, ?, ?, ?, 'legacy_preview')",
            (payload.profile_id, article_id, datetime.now(timezone.utc).isoformat(), json.dumps(history_item)),
        )
    return {"ok": True, "article_id": article_id, "profile_id": payload.profile_id}


@app.get("/api/results")
def results():
    if not RESULTS_PATH.exists():
        return {"available": False, "status": "not_run", "message": "Run the MIND-small pipeline to populate measured results."}
    try:
        report = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise ValueError("The evaluation report must be a JSON object")
        return {"available": True, "status": "ready", **report}
    except (OSError, json.JSONDecodeError, ValueError):
        return {"available": False, "status": "error", "message": "The local evaluation file could not be read."}


@app.get("/api/research-evidence")
def get_research_evidence():
    from .research_evidence import research_evidence
    return research_evidence()


@app.get("/api/source-health")
def source_health():
    return get_source_status()


@app.get("/api/collection-status")
def collection_status():
    interval = collection_interval_seconds()
    return {"categories": _scheduled_collection_status(), "retention_days": 7, "fresh_for_hours": 24,
            "schedule": {"enabled": interval > 0, "interval_seconds": interval or None}}


@app.get("/api/engagement")
def engagement_metrics(request: Request = None):
    feedback_types = ("save", "unsave", "hide", "unhide")
    if PUBLIC_DEMO_MODE:
        # A cross-reader aggregate would disclose activity from other public sessions.
        empty = {"served_items": 0, "viewport_exposures": 0, "previewed_items": 0,
                 "publisher_clicked_items": 0, "feedback_action_counts": {item: 0 for item in feedback_types},
                 "exposure_rate": None}
        return {**empty, "surfaces": {name: dict(empty) for name in ("for_you", "headlines", "search")},
                "position_funnel": [], "note": "Cross-reader engagement aggregates are disabled in public-demo mode."}
    with connect() as db:
        surface_rows = db.execute(
            """SELECT i.surface, COUNT(ii.article_id) AS served_items,
                SUM(CASE WHEN EXISTS(SELECT 1 FROM exposures ex WHERE ex.impression_id=ii.impression_id AND ex.article_id=ii.article_id) THEN 1 ELSE 0 END) AS viewport_exposures,
                SUM(CASE WHEN EXISTS(SELECT 1 FROM events ev WHERE ev.impression_id=ii.impression_id AND ev.article_id=ii.article_id AND ev.event_type='preview_open') THEN 1 ELSE 0 END) AS previewed_items,
                SUM(CASE WHEN EXISTS(SELECT 1 FROM events ev WHERE ev.impression_id=ii.impression_id AND ev.article_id=ii.article_id AND ev.event_type='publisher_click') THEN 1 ELSE 0 END) AS publisher_clicked_items
                FROM impressions i LEFT JOIN impression_items ii ON ii.impression_id=i.id
                GROUP BY i.surface"""
        ).fetchall()
        feedback_rows = db.execute(
            """SELECT i.surface, f.event_type, COUNT(*) AS action_count
                FROM feedback_events f JOIN impressions i ON i.id=f.impression_id
                GROUP BY i.surface, f.event_type"""
        ).fetchall()
        positions = db.execute(
            """SELECT ii.position, COUNT(*) AS served,
                SUM(CASE WHEN EXISTS(SELECT 1 FROM exposures ex WHERE ex.impression_id=ii.impression_id AND ex.article_id=ii.article_id) THEN 1 ELSE 0 END) AS exposed,
                SUM(CASE WHEN EXISTS(SELECT 1 FROM events ev WHERE ev.impression_id=ii.impression_id AND ev.article_id=ii.article_id AND ev.event_type='preview_open') THEN 1 ELSE 0 END) AS previewed,
                SUM(CASE WHEN EXISTS(SELECT 1 FROM events ev WHERE ev.impression_id=ii.impression_id AND ev.article_id=ii.article_id AND ev.event_type='publisher_click') THEN 1 ELSE 0 END) AS publisher_clicked
                FROM impression_items ii JOIN impressions i ON i.id=ii.impression_id
                WHERE i.surface IN ('for_you', 'headlines')
                GROUP BY ii.position ORDER BY ii.position"""
        ).fetchall()

    def empty_surface_metrics():
        return {
            "served_items": 0, "viewport_exposures": 0, "previewed_items": 0,
            "publisher_clicked_items": 0,
            "feedback_action_counts": {event_type: 0 for event_type in feedback_types},
        }

    surfaces = {name: empty_surface_metrics() for name in ("for_you", "headlines", "search")}
    for row in surface_rows:
        surfaces[row["surface"]] = {
            "served_items": row["served_items"],
            "viewport_exposures": row["viewport_exposures"],
            "previewed_items": row["previewed_items"],
            "publisher_clicked_items": row["publisher_clicked_items"],
            "feedback_action_counts": {event_type: 0 for event_type in feedback_types},
        }
    for row in feedback_rows:
        surface = surfaces.setdefault(row["surface"], empty_surface_metrics())
        if row["event_type"] in feedback_types:
            surface["feedback_action_counts"][row["event_type"]] = row["action_count"]
    for surface in surfaces.values():
        surface["exposure_rate"] = (
            surface["viewport_exposures"] / surface["served_items"]
            if surface["served_items"] else None
        )

    recommendation_surfaces = [surfaces.get(name, {}) for name in ("for_you", "headlines")]
    served = sum(surface.get("served_items", 0) for surface in recommendation_surfaces)
    exposures = sum(surface.get("viewport_exposures", 0) for surface in recommendation_surfaces)
    previewed = sum(surface.get("previewed_items", 0) for surface in recommendation_surfaces)
    publisher_clicked = sum(surface.get("publisher_clicked_items", 0) for surface in recommendation_surfaces)
    feedback_action_counts = {
        event_type: sum(surface.get("feedback_action_counts", {}).get(event_type, 0) for surface in recommendation_surfaces)
        for event_type in feedback_types
    }
    return {
        "served_items": served,
        "viewport_exposures": exposures,
        "previewed_items": previewed,
        "publisher_clicked_items": publisher_clicked,
        "feedback_action_counts": feedback_action_counts,
        "surfaces": surfaces,
        "exposure_rate": exposures / served if served else None,
        "position_funnel": [dict(row) for row in positions],
        "note": "These funnel counts include For You and Headlines impressions only; Search activity is reported separately by surface. An exposure means at least half of a story card was visible for one second; it does not mean the story was read. Feedback action counts are recorded signals, not current saved/hidden totals, reading events, or ranking inputs.",
    }


@app.get("/api/load-test")
def load_test_results():
    if not LOAD_TEST_PATH.exists():
        return {"available": False, "status": "not_run", "message": "No local load-test report is attached."}
    try:
        report = json.loads(LOAD_TEST_PATH.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise ValueError("The load-test report must be a JSON object")
    except (OSError, json.JSONDecodeError, ValueError):
        return {"available": False, "status": "error", "message": "The local load-test report could not be read."}
    return {
        "available": True,
        "status": "ready",
        "requests": report.get("requests"),
        "concurrency": report.get("concurrency"),
        "duration_seconds": report.get("duration_seconds"),
        "request_rate_per_second": report.get("request_rate_per_second"),
        "p50_latency_ms": report.get("p50_latency_ms"),
        "p95_latency_ms": report.get("p95_latency_ms"),
        "error_rate": report.get("error_rate"),
        "measurement": report.get("measurement"),
    }


@app.get("/api/metrics")
def request_metrics():
    with metrics_lock:
        samples = list(latencies)
    if not samples:
        return {"requests": 0, "p50_ms": None, "p95_ms": None}
    ordered = sorted(samples)
    p50 = max(0, math.ceil(0.50 * len(ordered)) - 1)
    p95 = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {"requests": len(samples), "p50_ms": round(ordered[p50], 2), "p95_ms": round(ordered[p95], 2)}
