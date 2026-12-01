"""Candidate features shared by offline evaluation and the live demo."""

from __future__ import annotations

import math
from collections import Counter
from typing import Iterable, Mapping

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

FEATURE_NAMES = ("recent_popularity", "content_similarity", "category_interest")
FEATURE_CONTRACT_VERSION = "newsrank-title-only-v2"
FEATURE_CONTRACT = {
    "version": FEATURE_CONTRACT_VERSION,
    "features": list(FEATURE_NAMES),
    "offline_mind": {
        "text_fields": ["title"],
        "encoder": "HashingVectorizer with 2^18 dimensions",
        "idf": "document counts from strictly earlier impressions",
        "time_semantics": "all impressions with the same timestamp are scored before state updates",
    },
    "online_serving": {
        "text_fields": ["title"],
        "encoder": "TfidfVectorizer fit on the local sample catalog and history",
        "idf": "fit to the current local request catalog",
    },
    "live_headlines": {
        "learned_ranker_qualified": False,
        "reason": "MIND offline results do not establish live publisher-feed benefit",
    },
}
TextVectorizer = TfidfVectorizer | HashingVectorizer


def article_text(article: Mapping) -> str:
    """Return only the title shared by MIND and publisher headline metadata."""
    return str(article.get("title", ""))


def make_vectorizer(articles: Iterable[Mapping]) -> tuple[TfidfVectorizer, dict[str, int]]:
    rows = list(articles)
    vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), max_features=80_000)
    matrix = vectorizer.fit_transform([article_text(row) for row in rows])
    return vectorizer, {str(row["id"]): i for i, row in enumerate(rows)}


def user_category_interest(history: Iterable[str], articles: Mapping[str, Mapping]) -> Counter:
    counts = Counter()
    for article_id in history:
        article = articles.get(str(article_id))
        if article:
            counts[str(article.get("category", "")).lower()] += 1
    total = sum(counts.values())
    return Counter({key: value / total for key, value in counts.items()}) if total else counts


def candidate_features(
    article: Mapping,
    history: Iterable[str],
    popularity: float,
    articles: Mapping[str, Mapping],
    vectorizer: TextVectorizer,
    article_rows: Mapping[str, int],
    article_matrix=None,
) -> list[float]:
    article_id = str(article.get("id", ""))
    return batch_candidate_features([article], history, {article_id: popularity}, articles,
                                    vectorizer, article_rows, article_matrix)[0]


def batch_candidate_features(
    candidates: Iterable[Mapping],
    history: Iterable[str],
    popularity: Mapping[str, float],
    articles: Mapping[str, Mapping],
    vectorizer: TextVectorizer,
    article_rows: Mapping[str, int],
    article_matrix=None,
    document_frequency: np.ndarray | None = None,
    document_count: int | None = None,
) -> list[list[float]]:
    candidates = list(candidates)
    history = [str(item) for item in history]
    interest = user_category_interest(history, articles)
    history_rows = [article_rows[item] for item in history if item in article_rows]
    candidate_rows = [article_rows.get(str(item.get("id", ""))) for item in candidates]
    similarities = np.zeros(len(candidates), dtype=float)
    if article_matrix is not None and history_rows and all(row is not None for row in candidate_rows):
        history_vectors = article_matrix[history_rows].tocsr()
        candidate_vectors = article_matrix[candidate_rows].tocsr()
        if document_frequency is not None and document_count is not None:
            def apply_idf(vectors):
                weighted = vectors.copy()
                idf = np.log((1 + document_count) / (1 + document_frequency[weighted.indices])) + 1
                weighted.data *= idf
                return weighted
            history_vectors = apply_idf(history_vectors)
            candidate_vectors = apply_idf(candidate_vectors)
        profile = np.asarray(history_vectors.mean(axis=0))
        similarities = np.asarray(cosine_similarity(candidate_vectors, profile)).reshape(-1)
    elif history:
        history_text = " ".join(article_text(articles[item]) for item in history if item in articles)
        if history_text:
            profile = vectorizer.transform([history_text])
            candidate_vectors = vectorizer.transform([article_text(item) for item in candidates])
            similarities = np.asarray(candidate_vectors.dot(profile.T).todense()).reshape(-1)
    return [[math.log1p(max(0.0, float(popularity.get(str(item.get("id", "")), 0.0)))),
             float(similarities[index]), float(interest.get(str(item.get("category", "")).lower(), 0.0))]
            for index, item in enumerate(candidates)]


def rank_score(features: list[float]) -> float:
    """Small deterministic fallback score for the live demo without a trained model."""
    popularity, similarity, category_interest = features
    return 0.18 * popularity + 2.0 * similarity + 1.3 * category_interest
