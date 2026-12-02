"""Conservative, title-only links between potentially related coverage."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable, Mapping
from urllib.parse import urlsplit

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


def _published_at(article: Mapping) -> datetime | None:
    value = article.get("published_at")
    if not value:
        return None
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _publisher_domain(article: Mapping) -> str:
    try:
        host = (urlsplit(str(article.get("url") or "")).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def related_coverage(
    articles: Iterable[Mapping],
    *,
    similarity_threshold: float = 0.32,
    max_age: timedelta = timedelta(hours=36),
) -> dict[str, list[str]]:
    """Map story IDs to plausible, recent coverage from another publisher.

    Matching is based only on title TF-IDF cosine similarity. A match also
    requires parseable, nearby timestamps and distinct publisher hostnames.
    This is a discovery hint, not evidence that the stories are accurate or
    independently corroborate one another.
    """
    rows: list[Mapping] = []
    seen_ids: set[str] = set()
    for article in articles:
        article_id = str(article.get("id") or "")
        title = str(article.get("title") or "").strip()
        if article_id and title and article_id not in seen_ids:
            seen_ids.add(article_id)
            rows.append(article)
    if len(rows) < 2:
        return {}

    try:
        vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
        vectors = vectorizer.fit_transform([str(row.get("title") or "") for row in rows])
    except ValueError:
        # Empty/stop-word-only titles cannot support a meaningful comparison.
        return {}

    similarities = cosine_similarity(vectors, dense_output=True)
    matches: dict[str, set[str]] = {}
    dates = [_published_at(row) for row in rows]
    domains = [_publisher_domain(row) for row in rows]
    for left in range(len(rows)):
        if dates[left] is None or not domains[left]:
            continue
        for right in range(left + 1, len(rows)):
            if dates[right] is None or not domains[right] or domains[left] == domains[right]:
                continue
            if abs(dates[left] - dates[right]) > max_age:
                continue
            if similarities[left, right] < similarity_threshold:
                continue
            first = str(rows[left]["id"])
            second = str(rows[right]["id"])
            matches.setdefault(first, set()).add(second)
            matches.setdefault(second, set()).add(first)

    return {article_id: sorted(related_ids) for article_id, related_ids in sorted(matches.items())}
