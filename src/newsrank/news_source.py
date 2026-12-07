"""Small cached adapters for current publisher headlines."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from statistics import median
from threading import Lock
from urllib.error import URLError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen

API_KEY = os.getenv("GNEWS_API_KEY", "").strip()
FREENEWSAPI_KEY = os.getenv("FREENEWSAPI_KEY", "").strip()
CACHE_SECONDS = 60 * 60
STALE_SECONDS = 2 * 60 * 60
ERROR_RETRY_SECONDS = 60
REQUEST_TIMEOUT_SECONDS = 4
SEARCH_MAX_QUERY_LENGTH = 160
SEARCH_RESULT_LIMIT = 20
SEARCH_CACHE_MAX_ENTRIES = 128
SEARCH_TIMESPANS = {"24h", "7d"}
GNEWS_SUPPORTED_COUNTRIES = {
    "AR", "AU", "BD", "BR", "CA", "CN", "CO", "EG", "FR", "DE", "GR", "HK",
    "IN", "ID", "IE", "IL", "IT", "JP", "MY", "MX", "NL", "NO", "PK", "PE",
    "PH", "PT", "RO", "RU", "SG", "ES", "SE", "CH", "TW", "TR", "UA", "GB", "US",
}
_cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_retry_after: dict[tuple[str, str], float] = {}
_cache_lock = Lock()
_search_cache: dict[tuple[str, str, str], tuple[float, list[dict], str]] = {}
_search_retry_after: dict[tuple[str, str, str], float] = {}
_search_cache_lock = Lock()
_free_request_lock = Lock()
_status_lock = Lock()
_provider_history: deque[dict] = deque(maxlen=500)
_free_last_request = 0.0
_gnews_last_request = 0.0
_gnews_request_lock = Lock()
_gnews_page_cache: dict[tuple[str, str, int], tuple[float, list[dict], bool]] = {}
FREENEWS_DETAIL_LIMIT = 3
# GNews allows pagination through 1,000 articles; this adapter requests 10 per page.
GNEWS_MAX_FEED_PAGE = 100
COUNTRIES = {
    "BD": ("Bangladesh", "bangladesh"),
    "US": ("United States", "unitedstates"),
    "GB": ("United Kingdom", "unitedkingdom"),
    "IN": ("India", "india"),
    "PK": ("Pakistan", "pakistan"),
    "CA": ("Canada", "canada"),
    "AU": ("Australia", "australia"),
    "NZ": ("New Zealand", "newzealand"),
    "SG": ("Singapore", "singapore"),
    "ZA": ("South Africa", "southafrica"),
    "NG": ("Nigeria", "nigeria"),
    "KE": ("Kenya", "kenya"),
    "IE": ("Ireland", "ireland"),
    "AE": ("United Arab Emirates", "unitedarabemirates"),
    "FR": ("France", "france"),
    "DE": ("Germany", "germany"),
    "IT": ("Italy", "italy"),
    "ES": ("Spain", "spain"),
    "JP": ("Japan", "japan"),
    "BR": ("Brazil", "brazil"),
    "MY": ("Malaysia", "malaysia"),
    "PH": ("Philippines", "philippines"),
    "ID": ("Indonesia", "indonesia"),
    "TH": ("Thailand", "thailand"),
    "EG": ("Egypt", "egypt"),
    "SA": ("Saudi Arabia", "saudiarabia"),
    "UA": ("Ukraine", "ukraine"),
    "IL": ("Israel", "israel"),
    "KR": ("South Korea", "southkorea"),
    "MX": ("Mexico", "mexico"),
}
RSS_FEEDS = {
    category: tuple(dict.fromkeys(
        value.strip() for value in os.getenv(f"NEWS_RSS_{category.upper()}", "").split(",") if value.strip()
    ))[:3]
    for category in ("general", "world", "business", "technology", "science", "health", "sports", "entertainment")
}

_CATEGORIES = {
    "general": "Top headlines",
    "world": "World",
    "business": "Business",
    "technology": "Technology",
    "science": "Science",
    "health": "Health",
    "sports": "Sports",
    "entertainment": "Entertainment",
}
_TONES = {"general": "amber", "world": "amber", "business": "gold", "technology": "violet", "science": "indigo", "health": "rose", "sports": "green", "entertainment": "rose"}


def fetch_headlines(category: str, *, country: str = "", force_refresh: bool = False) -> tuple[list[dict], str]:
    """Return normalized headlines and a source state without exposing API errors."""
    category = category if category in _CATEGORIES else "general"
    country = country.upper()
    cache_key = (category, country)
    if force_refresh:
        with _cache_lock:
            for key in [key for key in _gnews_page_cache if key[:2] == cache_key]:
                del _gnews_page_cache[key]
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached and not force_refresh and now - cached[0] < CACHE_SECONDS:
            return [dict(article) for article in cached[1]], "live"
        if _retry_after.get(cache_key, 0) > now:
            if cached and now - cached[0] < STALE_SECONDS:
                return [dict(article) for article in cached[1]], "stale"
            return [], "unavailable"
        try:
            articles = _request_sources(category, country)
        except (OSError, ValueError, NewsSourceError):
            articles = []
        if articles:
            _cache[cache_key] = (time.monotonic(), articles)
            _retry_after.pop(cache_key, None)
            return [dict(article) for article in articles], "live"
        _retry_after[cache_key] = time.monotonic() + ERROR_RETRY_SECONDS
        if cached and time.monotonic() - cached[0] < STALE_SECONDS:
            return [dict(article) for article in cached[1]], "stale"
        return [], "unavailable"


def normalize_search_query(query: str) -> str:
    """Reduce user input to a bounded plain-text phrase for GDELT query syntax."""
    text = " ".join(str(query).split())
    if not text or len(text) > SEARCH_MAX_QUERY_LENGTH:
        raise ValueError("Invalid search query")
    # Keep words and simple intra-word apostrophe/hyphen punctuation only. Wrapping
    # this phrase below prevents user input from supplying GDELT operators/filters.
    words = re.findall(r"[\w]+(?:[-'’][\w]+)*", text, flags=re.UNICODE)
    normalized = " ".join(words)
    if not normalized:
        raise ValueError("Invalid search query")
    return normalized


def fetch_search_headlines(
    query: str,
    *,
    country: str = "",
    timespan: str = "24h",
    force_refresh: bool = False,
) -> tuple[list[dict], str, str | None]:
    """Search GDELT first, then configured search providers after provider errors."""
    normalized_query = normalize_search_query(query)
    country = country.upper()
    if country and country not in COUNTRIES:
        raise ValueError("Unsupported country selection")
    if timespan not in SEARCH_TIMESPANS:
        raise ValueError("Unsupported search time range")
    cache_key = (normalized_query.casefold(), country, timespan)
    now = time.monotonic()
    with _search_cache_lock:
        cached = _search_cache.get(cache_key)
        if cached and not force_refresh and now - cached[0] < CACHE_SECONDS:
            return _filter_search_window(cached[1], timespan), "live", cached[2]
        if not force_refresh and _search_retry_after.get(cache_key, 0) > now:
            if cached and now - cached[0] < STALE_SECONDS:
                articles = _filter_search_window(cached[1], timespan, require_timestamp=True)
                return articles, "stale" if articles else "unavailable", cached[2] if articles else None
            return [], "unavailable", None

    providers = [("GDELT", lambda: _request_gdelt_search(normalized_query, country=country, timespan=timespan))]
    if API_KEY and (not country or country in GNEWS_SUPPORTED_COUNTRIES):
        providers.append(("GNews", lambda: _request_gnews_search(normalized_query, country=country, timespan=timespan)))
    if FREENEWSAPI_KEY and _supports_freenews_title_search(normalized_query):
        providers.append(("FreeNewsApi.io", lambda: _request_freenews_search(normalized_query, country=country, timespan=timespan)))

    for provider, fetch in providers:
        started = time.perf_counter()
        try:
            articles = fetch()
        except (OSError, ValueError, NewsSourceError) as error:
            _record_search_check(provider, [], started, error=error)
            continue

        articles = _filter_search_window(articles, timespan)
        _record_search_check(provider, articles, started)
        with _search_cache_lock:
            _search_cache[cache_key] = (time.monotonic(), articles, provider)
            _search_retry_after.pop(cache_key, None)
            while len(_search_cache) > SEARCH_CACHE_MAX_ENTRIES:
                oldest = min(_search_cache, key=lambda key: _search_cache[key][0])
                _search_cache.pop(oldest, None)
                _search_retry_after.pop(oldest, None)
        # A valid empty response means this provider found no matching headlines.
        return [dict(article) for article in articles], "live", provider

    with _search_cache_lock:
        _search_retry_after[cache_key] = time.monotonic() + ERROR_RETRY_SECONDS
        while len(_search_retry_after) > SEARCH_CACHE_MAX_ENTRIES:
            oldest_retry = min(_search_retry_after, key=_search_retry_after.get)
            _search_retry_after.pop(oldest_retry, None)
        cached = _search_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < STALE_SECONDS:
            articles = _filter_search_window(cached[1], timespan, require_timestamp=True)
            if articles:
                return articles, "stale", cached[2]
    return [], "unavailable", None


def _filter_search_window(articles: list[dict], timespan: str, *, require_timestamp: bool = False) -> list[dict]:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24 if timespan == "24h" else 24 * 7)
    filtered = []
    for article in articles:
        raw_timestamp = str(article.get("published_at") or "").strip()
        try:
            timestamp = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            timestamp = timestamp.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            if not require_timestamp:
                filtered.append(dict(article))
            continue
        if cutoff <= timestamp <= now + timedelta(hours=1):
            filtered.append(dict(article))
    return filtered


def _supports_freenews_title_search(query: str) -> bool:
    tokens = re.findall(r"[a-z0-9]+", query.casefold())
    return bool(tokens) and len(tokens) <= 5 and all(len(token) >= 3 for token in tokens)


def _record_search_check(provider: str, articles: list[dict], started: float, *, error: Exception | None = None) -> None:
    newest = max((str(item.get("published_at") or "") for item in articles), default=None) or None
    with _status_lock:
        _provider_history.appendleft({
            "provider": provider, "category": "Search", "checked_at": datetime.now(timezone.utc).isoformat(),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "status": "error" if error else "ok" if articles else "empty",
            "error_type": type(error).__name__ if error else None,
            "article_count": len(articles), "newest_story_at": newest,
        })


def can_fetch_gnews_page(page: int) -> bool:
    return bool(API_KEY) and 2 <= page <= GNEWS_MAX_FEED_PAGE


def fetch_gnews_page(category: str, page: int, country: str = "") -> tuple[list[dict], bool]:
    """Fetch one cached GNews page for scroll continuation, respecting its free-plan rate."""
    category = category if category in _CATEGORIES else "general"
    country = country.upper()
    if not can_fetch_gnews_page(page):
        return [], False
    key = (category, country, page)
    now = time.monotonic()
    with _cache_lock:
        cached = _gnews_page_cache.get(key)
        if cached and now - cached[0] < CACHE_SECONDS:
            return [dict(article) for article in cached[1]], cached[2]

    started = time.perf_counter()
    try:
        articles = _request_headlines(category, page=page, country=country)
    except NewsSourceError:
        with _status_lock:
            _provider_history.appendleft({
                "provider": "GNews", "category": category, "checked_at": datetime.now(timezone.utc).isoformat(),
                "latency_ms": round((time.perf_counter() - started) * 1000, 2), "status": "error",
                "error_type": "NewsSourceError", "article_count": 0, "newest_story_at": None,
            })
        raise
    has_more = len(articles) >= 10 and page < GNEWS_MAX_FEED_PAGE
    newest_story_at = max((str(item.get("published_at") or "") for item in articles), default=None) or None
    with _status_lock:
        _provider_history.appendleft({
            "provider": "GNews", "category": category, "checked_at": datetime.now(timezone.utc).isoformat(),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "status": "ok" if articles else "empty", "error_type": None,
            "article_count": len(articles), "newest_story_at": newest_story_at,
        })
    with _cache_lock:
        _gnews_page_cache[key] = (time.monotonic(), articles, has_more)
    return [dict(article) for article in articles], has_more


def _request_sources(category: str, country: str = "") -> list[dict]:
    """Fetch configured sources concurrently, preferring FreeNewsApi when keyed."""
    tasks = []
    if FREENEWSAPI_KEY:
        tasks.append(("FreeNewsApi.io", lambda: _request_freenews(category, country)))
    if API_KEY:
        tasks.append(("GNews", lambda: _request_headlines(category, country=country)))
    tasks.append(("GDELT", lambda: _request_gdelt(category, country)))
    # User-configured RSS feeds have no standard country filter, so omit them for country-focused feeds.
    if not country:
        tasks.extend(("RSS", lambda feed_url=feed_url: _request_rss(feed_url, category))
                     for feed_url in RSS_FEEDS[category])

    def fetch(provider: str, request) -> list[dict]:
        started = time.perf_counter()
        try:
            articles = request()
            status = "ok" if articles else "empty"
            error_type = None
        except Exception as error:
            articles = []
            status = "error"
            error_type = type(error).__name__
        dates = []
        for item in articles:
            value = str(item.get("published_at") or "")
            if not value:
                continue
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                parsed = parsed.replace(tzinfo=parsed.tzinfo or timezone.utc)
                dates.append((parsed, value))
            except ValueError:
                continue
        record = {
            "provider": provider,
            "category": category,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "status": status,
            "error_type": error_type,
            "article_count": len(articles),
            "newest_story_at": max(dates, key=lambda pair: pair[0])[1] if dates else None,
        }
        with _status_lock:
            _provider_history.appendleft(record)
        return articles

    results = []
    with ThreadPoolExecutor(max_workers=min(5, len(tasks))) as pool:
        futures = [pool.submit(fetch, provider, request) for provider, request in tasks]
        for future in futures:
            results.extend(future.result())
    return _merge_articles(results)


def get_source_status() -> dict:
    """Return key-free provider health summaries and recent process-local checks."""
    configured = {
        "FreeNewsApi.io": bool(FREENEWSAPI_KEY),
        "GNews": bool(API_KEY),
        "GDELT": True,
        "RSS": any(RSS_FEEDS.values()),
    }
    with _status_lock:
        history = list(_provider_history)
    providers = []
    for name, is_configured in configured.items():
        checks = [item for item in history if item["provider"] == name][:20]
        latest = checks[0] if checks else None
        completed = [item for item in checks if item["status"] in {"ok", "empty"}]
        providers.append({
            "provider": name,
            "configured": is_configured,
            "feed_count": sum(len(feeds) for feeds in RSS_FEEDS.values()) if name == "RSS" else None,
            "checks": len(checks),
            "success_rate": len(completed) / len(checks) if checks else None,
            "p50_latency_ms": round(median(item["latency_ms"] for item in checks), 2) if checks else None,
            **(latest or {}),
        })
    return {"providers": providers, "recent_checks": history[:50], "history_scope": "Recent checks held in this API process; reset on restart."}


def _request_gdelt(category: str, country: str = "") -> list[dict]:
    terms = {
        "general": '(world OR politics OR business OR technology OR science OR health OR sports OR entertainment)',
        "world": '(world OR politics OR government OR election OR diplomacy)',
        "business": '(business OR economy OR markets OR company OR finance)',
        "technology": '(technology OR software OR "artificial intelligence" OR cybersecurity OR chips)',
        "science": '(science OR research OR space OR climate OR discovery)',
        "health": '(health OR medicine OR hospital OR disease OR public health)',
        "sports": '(sports OR football OR soccer OR cricket OR tennis OR basketball)',
        "entertainment": '(entertainment OR film OR movie OR music OR celebrities OR culture)',
    }[category]
    return _request_gdelt_query(terms, category, country=country, timespan="24h", maxrecords=10)


def _request_gdelt_search(query: str, *, country: str = "", timespan: str = "24h") -> list[dict]:
    normalized_query = normalize_search_query(query)
    if timespan not in SEARCH_TIMESPANS:
        raise ValueError("Unsupported search time range")
    return _request_gdelt_query(
        f'"{normalized_query}"', "general", country=country, timespan=timespan,
        maxrecords=SEARCH_RESULT_LIMIT,
    )


def _request_gdelt_query(
    query_text: str,
    category: str,
    *,
    country: str = "",
    timespan: str = "24h",
    maxrecords: int = 10,
) -> list[dict]:
    source_country = f" sourcecountry:{COUNTRIES[country][1]}" if country in COUNTRIES else ""
    query = urlencode({
        "query": f"{query_text}{source_country} sourcelang:english",
        "mode": "ArtList",
        "format": "json",
        "maxrecords": maxrecords,
        "timespan": timespan,
        "sort": "DateDesc",
    })
    request = Request(
        f"https://api.gdeltproject.org/api/v2/doc/doc?{query}",
        headers={"Accept": "application/json", "User-Agent": "NewsRank/0.1"},
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read())
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        raise NewsSourceError("GDELT request failed") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("articles"), list):
        raise NewsSourceError("GDELT returned an invalid article list")

    result = []
    for item in payload["articles"]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        title = html.unescape(str(item.get("title") or "")).strip()
        image_url = _safe_image_url(item.get("socialimage"))
        parsed_url = urlsplit(url)
        if not title or parsed_url.scheme != "https" or not parsed_url.hostname:
            continue
        domain = str(item.get("domain") or parsed_url.hostname).strip().lower()
        publisher = domain if re.fullmatch(r"[a-z0-9.-]+", domain) else "News publisher"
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
            "source_url": f"https://{publisher}" if publisher != "News publisher" else "",
            "url": url,
            "image_url": image_url,
            "published_at": _normalize_published_at(item.get("seendate")),
            "provider_rank": len(result),
            "provider_name": "GDELT",
        })
    return result[:maxrecords]


def _request_rss(feed_url: str, category: str) -> list[dict]:
    """Read RSS/Atom headline metadata only; descriptions and article bodies are discarded."""
    parsed_feed = urlsplit(feed_url)
    if parsed_feed.scheme != "https" or not parsed_feed.hostname:
        return []
    request = Request(feed_url, headers={"Accept": "application/rss+xml, application/atom+xml, application/xml", "User-Agent": "NewsRank/0.1"})
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            body = response.read(1_000_001)
    except (URLError, TimeoutError) as error:
        raise NewsSourceError("RSS request failed") from error
    if len(body) > 1_000_000:
        raise NewsSourceError("RSS feed is too large")
    root = ET.fromstring(body)

    def local_name(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    def child_text(element, names: set[str]) -> str:
        for child in element:
            if local_name(child.tag) in names:
                if child.attrib.get("rel", "alternate").lower() == "self":
                    continue
                value = child.attrib.get("href", "") or child.text or ""
                if value.strip():
                    return html.unescape(value.strip())
        return ""

    channel = next((element for element in root.iter() if local_name(element.tag) == "channel"), root)
    publisher = child_text(channel, {"title"}) or parsed_feed.hostname
    home_url = child_text(channel, {"link"})
    if urlsplit(home_url).scheme != "https":
        home_url = ""
    entries = [element for element in root.iter() if local_name(element.tag) in {"item", "entry"}]
    result = []
    for entry in entries[:10]:
        title = child_text(entry, {"title"})
        url = child_text(entry, {"link"})
        image_url = ""
        for media in entry.iter():
            media_name = local_name(media.tag)
            is_enclosure = media_name == "enclosure" or (media_name == "link" and media.attrib.get("rel") == "enclosure")
            if media_name in {"thumbnail", "content"} or is_enclosure:
                if media_name != "enclosure" or str(media.attrib.get("type", "")).startswith("image/"):
                    if is_enclosure and not str(media.attrib.get("type", "")).startswith("image/"):
                        continue
                    image_url = _safe_image_url(media.attrib.get("url") or media.attrib.get("href"))
                    if image_url:
                        break
        parsed_url = urlsplit(url)
        if not title or parsed_url.scheme != "https" or not parsed_url.hostname:
            continue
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
            "source_url": home_url,
            "url": url,
            "image_url": image_url,
            "published_at": _normalize_published_at(child_text(entry, {"pubdate", "published", "updated", "date"})),
            "provider_rank": len(result),
            "provider_name": "RSS",
        })
    return result


def _merge_articles(*article_lists: list[dict]) -> list[dict]:
    """Deduplicate links and keep usable image metadata for the same article."""
    result = []
    by_url = {}
    for articles in article_lists:
        for article in articles:
            key = _canonical_url(str(article.get("url") or ""))
            if not key:
                continue
            image_url = _safe_image_url(article.get("image_url"))
            if key in by_url:
                # Provider order, headline, publisher, and original link still
                # belong to the first result. Only fill missing image metadata
                # from another result for this exact canonical article.
                item = by_url[key]
                if not item.get("image_url") and image_url:
                    item["image_url"] = image_url
                continue
            item = dict(article)
            item["image_url"] = image_url
            item["provider_rank"] = len(result)
            by_url[key] = item
            result.append(item)
    return result


def _canonical_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return ""
    tracking = {"fbclid", "gclid", "mc_cid", "mc_eid"}
    query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
             if not key.lower().startswith("utm_") and key.lower() not in tracking]
    return parsed._replace(netloc=parsed.netloc.lower(), fragment="", query=urlencode(query)).geturl()


def _normalize_published_at(value) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if re.fullmatch(r"\d{8}T\d{6}Z", raw):
        try:
            return datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).isoformat()
        except ValueError:
            return raw
    try:
        return parsedate_to_datetime(raw).isoformat()
    except (TypeError, ValueError, OverflowError):
        return raw


def _safe_image_url(value) -> str:
    """Accept well-formed HTTPS image metadata, not insecure or malformed URLs."""
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if not url or len(url) > 8192 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        return ""
    # A protocol-relative thumbnail can be resolved using HTTPS. Do not
    # silently upgrade an explicit HTTP URL or fetch images on the server.
    if url.startswith("//"):
        url = "https:" + url
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or "\\" in url):
            return ""
        # Accessing port validates malformed or out-of-range port values.
        _ = parsed.port
    except ValueError:
        return ""
    return url


class NewsSourceError(Exception):
    pass


def _request_gnews_json(endpoint: str, params: dict) -> dict:
    request_params = {**params, "apikey": API_KEY}
    query = urlencode(request_params)
    request = Request(
        f"https://gnews.io/api/v4/{endpoint}?{query}",
        headers={"Accept": "application/json", "User-Agent": "NewsRank/0.1"},
    )
    global _gnews_last_request
    with _gnews_request_lock:
        delay = 1.05 - (time.monotonic() - _gnews_last_request)
        if delay > 0:
            time.sleep(delay)
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read())
        except (URLError, TimeoutError, json.JSONDecodeError) as error:
            raise NewsSourceError("The news provider request failed") from error
        finally:
            _gnews_last_request = time.monotonic()
    if not isinstance(payload, dict) or not isinstance(payload.get("articles"), list):
        raise NewsSourceError("The news provider returned an invalid article list")
    return payload


def _request_headlines(category: str, page: int = 1, country: str = "") -> list[dict]:
    params = {"category": category, "lang": "en", "max": 10, "page": page}
    if country in COUNTRIES:
        params["country"] = country.lower()
    payload = _request_gnews_json("top-headlines", params)
    return _normalize_articles(payload["articles"], category)


def _request_gnews_search(query: str, *, country: str = "", timespan: str = "24h") -> list[dict]:
    if timespan not in SEARCH_TIMESPANS:
        raise ValueError("Unsupported search time range")
    params = {
        "q": normalize_search_query(query), "lang": "en", "max": 10, "sortby": "relevance",
        "in": "title,description", "nullable": "description,image",
        "from": (datetime.now(timezone.utc) - timedelta(hours=24 if timespan == "24h" else 24 * 7)).isoformat(),
    }
    if country in GNEWS_SUPPORTED_COUNTRIES:
        params["country"] = country.lower()
    payload = _request_gnews_json("search", params)
    return _normalize_articles(payload["articles"], "general")


def _request_freenews(category: str, country: str = "", *, query: str | None = None, timespan: str = "24h") -> list[dict]:
    filters = {"language": "en", "order_by": "recent"}
    if query is not None:
        if timespan not in SEARCH_TIMESPANS or not _supports_freenews_title_search(query):
            raise ValueError("Search phrase is not supported by the title-only provider")
        filters["in_title"] = normalize_search_query(query)
        now = datetime.now(timezone.utc)
        filters["published_after"] = (now - timedelta(hours=24 if timespan == "24h" else 24 * 7)).isoformat()
        filters["published_before"] = now.isoformat()
    elif category != "general":
        filters["topic"] = category
    if country in COUNTRIES:
        filters["country"] = country
    listing = _freenews_request("/v1/news", filters)
    items = listing.get("data") if isinstance(listing, dict) else None
    if not isinstance(items, list):
        raise NewsSourceError("FreeNewsApi returned an invalid article list")

    result = []
    for item in items[:FREENEWS_DETAIL_LIMIT]:
        if not isinstance(item, dict) or not item.get("uuid"):
            continue
        detail = _freenews_request("/v1/details", {"uuid": str(item["uuid"])})
        article = detail.get("data") if isinstance(detail, dict) else None
        if not isinstance(article, dict):
            continue
        url = str(article.get("original_url") or "").strip()
        title = html.unescape(str(article.get("title") or item.get("title") or "")).strip()
        publisher = html.unescape(str(article.get("publisher") or item.get("publisher") or "Publisher")).strip()
        image_url = _safe_image_url(article.get("thumbnail"))
        parsed_url = urlsplit(url)
        if not title or parsed_url.scheme != "https" or not parsed_url.hostname:
            continue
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
            "published_at": _normalize_published_at(article.get("published_at") or item.get("published_at")),
            "provider_rank": len(result),
            "provider_name": "FreeNewsApi.io",
        })
    return result


def _request_freenews_search(query: str, *, country: str = "", timespan: str = "24h") -> list[dict]:
    return _request_freenews("general", country, query=query, timespan=timespan)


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
            with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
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
        image_url = _safe_image_url(item.get("image"))
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        source_name = html.unescape(str(source.get("name") or "Publisher")).strip()
        if not title or urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
            continue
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
            "published_at": _normalize_published_at(item.get("publishedAt")),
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
        ("Health", {"health", "medicine", "medical", "hospital", "doctor", "disease", "patient"}),
        ("Science", {"science", "research", "space", "study", "climate", "discovery"}),
        ("Entertainment", {"culture", "film", "movie", "music", "book", "artist", "entertainment", "celebrity"}),
        ("World", {"world", "government", "election", "war", "president", "minister"}),
    )
    return next((name for name, words in topics if tokens & words), "World")


def clear_cache() -> None:
    """Clear the in-process cache; used by isolated tests."""
    with _cache_lock:
        _cache.clear()
        _gnews_page_cache.clear()
        _retry_after.clear()
    with _search_cache_lock:
        _search_cache.clear()
        _search_retry_after.clear()
