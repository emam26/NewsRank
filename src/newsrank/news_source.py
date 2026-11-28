"""Small cached adapters for current publisher headlines."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
from threading import Lock
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

API_KEY = os.getenv("GNEWS_API_KEY", "").strip()
FREENEWSAPI_KEY = os.getenv("FREENEWSAPI_KEY", "").strip()
CACHE_SECONDS = 60 * 60
STALE_SECONDS = 2 * 60 * 60
ERROR_RETRY_SECONDS = 60
_cache: dict[str, tuple[float, list[dict]]] = {}
_retry_after: dict[str, float] = {}
_cache_lock = Lock()
_free_request_lock = Lock()
_free_last_request = 0.0

_CATEGORIES = {
    "general": "Top headlines",
    "technology": "Technology",
    "sports": "Sports",
}
_TONES = {"general": "amber", "technology": "violet", "sports": "green"}


def fetch_headlines(category: str) -> tuple[list[dict], str]:
    """Return normalized headlines and a source state without exposing API errors."""
    if not API_KEY:
        return _fetch_freenews(category) if FREENEWSAPI_KEY else ([], "demo")

    category = category if category in _CATEGORIES else "general"
    now = time.monotonic()
    use_backup = False
    with _cache_lock:
        cached = _cache.get(category)
        if cached and now - cached[0] < CACHE_SECONDS:
            return [dict(article) for article in cached[1]], "live"
        if _retry_after.get(category, 0) > now:
            if cached and now - cached[0] < STALE_SECONDS:
                return [dict(article) for article in cached[1]], "stale"
            use_backup = True
        else:
            try:
                articles = _request_headlines(category)
            except (OSError, ValueError, NewsSourceError):
                _retry_after[category] = now + ERROR_RETRY_SECONDS
                if cached and now - cached[0] < STALE_SECONDS:
                    return [dict(article) for article in cached[1]], "stale"
                use_backup = True
            else:
                if not articles:
                    _retry_after[category] = now + ERROR_RETRY_SECONDS
                    if cached and now - cached[0] < STALE_SECONDS:
                        return [dict(article) for article in cached[1]], "stale"
                    use_backup = True
                else:
                    _cache[category] = (time.monotonic(), articles)
                    _retry_after.pop(category, None)
                    return [dict(article) for article in articles], "live"
    return _fetch_freenews(category) if use_backup else ([], "unavailable")


class NewsSourceError(Exception):
    pass


def _request_headlines(category: str) -> list[dict]:
    query = urlencode({"category": category, "lang": "en", "max": 10, "apikey": API_KEY})
    request = Request(
        f"https://gnews.io/api/v4/top-headlines?{query}",
        headers={"Accept": "application/json", "User-Agent": "NewsRank/0.1"},
    )
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read())
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        raise NewsSourceError("The news provider request failed") from error

    if not isinstance(payload, dict) or not isinstance(payload.get("articles"), list):
        raise NewsSourceError("The news provider returned an invalid response")

    return _normalize_articles(payload["articles"], category)


def _fetch_freenews(category: str) -> tuple[list[dict], str]:
    """Use FreeNewsApi only when GNews is not configured or cannot serve a feed."""
    if not FREENEWSAPI_KEY:
        return [], "unavailable"

    category = category if category in _CATEGORIES else "general"
    now = time.monotonic()
    cache_key = f"freenews:{category}"
    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached and now - cached[0] < CACHE_SECONDS:
            return [dict(article) for article in cached[1]], "live"
        if _retry_after.get(cache_key, 0) > now:
            if cached and now - cached[0] < STALE_SECONDS:
                return [dict(article) for article in cached[1]], "stale"
            return [], "unavailable"
        try:
            articles = _request_freenews(category)
        except (OSError, ValueError, NewsSourceError):
            _retry_after[cache_key] = now + ERROR_RETRY_SECONDS
            if cached and now - cached[0] < STALE_SECONDS:
                return [dict(article) for article in cached[1]], "stale"
            return [], "unavailable"
        if not articles:
            _retry_after[cache_key] = now + ERROR_RETRY_SECONDS
            if cached and now - cached[0] < STALE_SECONDS:
                return [dict(article) for article in cached[1]], "stale"
            return [], "unavailable"
        _cache[cache_key] = (time.monotonic(), articles)
        _retry_after.pop(cache_key, None)
        return [dict(article) for article in articles], "live"


def _request_freenews(category: str) -> list[dict]:
    topic = {"technology": "technology", "sports": "sports", "general": "world"}[category]
    listing = _freenews_request("/v1/news", {"language": "en", "country": "US", "topic": topic, "order_by": "recent"})
    items = listing.get("data") if isinstance(listing, dict) else None
    if not isinstance(items, list):
        raise NewsSourceError("FreeNewsApi returned an invalid article list")

    result = []
    for item in items[:10]:
        if not isinstance(item, dict) or not item.get("uuid"):
            continue
        detail = _freenews_request("/v1/details", {"uuid": str(item["uuid"])})
        article = detail.get("data") if isinstance(detail, dict) else None
        if not isinstance(article, dict):
            continue
        url = str(article.get("original_url") or "").strip()
        title = html.unescape(str(article.get("title") or item.get("title") or "")).strip()
        publisher = html.unescape(str(article.get("publisher") or item.get("publisher") or "Publisher")).strip()
        image_url = str(article.get("thumbnail") or "").strip()
        parsed_url = urlsplit(url)
        parsed_image = urlsplit(image_url)
        if not title or parsed_url.scheme != "https" or not parsed_url.hostname:
            continue
        if parsed_image.scheme != "https" or not parsed_image.hostname:
            image_url = ""
        result.append({
            "id": hashlib.sha256(url.encode("utf-8")).hexdigest()[:16],
            "category": _article_category(category, title, ""),
            "subcategory": publisher,
            "title": title[:300],
            "summary": "",
            "byline": publisher,
            "minutes": 0,
            "tone": _TONES.get(category, "amber"),
            "source_name": publisher,
            "source_url": "",
            "url": url,
            "image_url": image_url,
            "published_at": str(article.get("published_at") or item.get("published_at") or ""),
            "provider_rank": len(result),
            "provider_name": "FreeNewsApi.io",
        })
    return result


def _freenews_request(path: str, params: dict[str, str]) -> dict:
    """Call FreeNewsApi at its documented 2 requests/second maximum."""
    global _free_last_request
    with _free_request_lock:
        delay = 0.51 - (time.monotonic() - _free_last_request)
        if delay > 0:
            time.sleep(delay)
        query = urlencode(params)
        request = Request(
            f"https://api.freenewsapi.io{path}?{query}",
            headers={"Accept": "application/json", "User-Agent": "NewsRank/0.1", "x-api-key": FREENEWSAPI_KEY},
        )
        try:
            with urlopen(request, timeout=10) as response:
                payload = json.loads(response.read())
        except (URLError, TimeoutError, json.JSONDecodeError) as error:
            raise NewsSourceError("FreeNewsApi request failed") from error
        finally:
            _free_last_request = time.monotonic()
    if not isinstance(payload, dict):
        raise NewsSourceError("FreeNewsApi returned an invalid response")
    return payload


def _normalize_articles(items: list, category: str) -> list[dict]:
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        title = html.unescape(str(item.get("title") or "")).strip()
        image_url = str(item.get("image") or "").strip()
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        source_name = html.unescape(str(source.get("name") or "Publisher")).strip()
        if not title or urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
            continue
        if urlsplit(image_url).scheme != "https" or not urlsplit(image_url).hostname:
            image_url = ""

        source_category = _article_category(category, title, str(item.get("description") or ""))
        result.append({
            "id": hashlib.sha256(url.encode("utf-8")).hexdigest()[:16],
            "category": source_category,
            "subcategory": source_name,
            "title": title[:300],
            "summary": html.unescape(str(item.get("description") or "")).strip()[:500],
            "byline": source_name,
            "minutes": 0,
            "tone": _TONES.get(category, "amber"),
            "source_name": source_name,
            "source_url": str(source.get("url") or ""),
            "url": url,
            "image_url": image_url,
            "published_at": str(item.get("publishedAt") or ""),
            "provider_rank": len(result),
            "provider_name": "GNews",
        })
    return result


def _article_category(category: str, title: str, description: str) -> str:
    if category != "general":
        return _CATEGORIES[category]
    tokens = set(re.findall(r"[a-z0-9]+", f"{title} {description}".lower()))
    topics = (
        ("Technology", {"technology", "software", "ai", "chip", "cyber", "robot"}),
        ("Sports", {"sport", "sports", "football", "soccer", "cricket", "tennis", "basketball"}),
        ("Business", {"business", "market", "markets", "company", "economy", "stock", "trade"}),
        ("Science", {"science", "research", "space", "study", "climate", "health"}),
        ("Culture", {"culture", "film", "music", "book", "artist", "entertainment"}),
        ("World", {"world", "government", "election", "war", "president", "minister"}),
    )
    return next((name for name, words in topics if tokens & words), "World")


def clear_cache() -> None:
    """Clear the in-process cache; used by isolated tests."""
    with _cache_lock:
        _cache.clear()
        _retry_after.clear()
