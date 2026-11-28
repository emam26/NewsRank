from __future__ import annotations

import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np

from .features import article_text, batch_candidate_features, make_vectorizer, rank_score

ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = ROOT / "artifacts" / "ranker.joblib"


def load_catalog() -> list[dict]:
    return json.loads((Path(__file__).with_name("sample_articles.json")).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _load_ranker():
    if not MODEL_PATH.exists():
        return None
    try:
        return joblib.load(MODEL_PATH)
    except Exception:
        return None


def rank_articles(
    articles: list[dict],
    history: list[str],
    limit: int,
    trending: bool = False,
    history_articles: list[dict] | None = None,
    preserve_source_order: bool = False,
    use_ranker: bool = True,
) -> list[dict]:
    all_articles = list({article["id"]: article for article in [*(history_articles or []), *articles]}.values())
    by_id = {article["id"]: article for article in all_articles}
    vectorizer, rows = make_vectorizer(all_articles)
    matrix = vectorizer.transform([article_text(article) for article in all_articles])
    popularity = Counter({a["id"]: float(a.get("popularity", 0)) for a in articles})
    for item in history:
        popularity[item] += 1
    if preserve_source_order:
        ordered = sorted(articles, key=lambda article: article.get("provider_rank", 0))
        scored = [({**article, "reason": "Top headline from the news provider"}, -index)
                  for index, article in enumerate(ordered)]
    elif trending or not history:
        scored = [({**article, "reason": "Demo popularity score"}, popularity[article["id"]]) for article in articles]
    else:
        features = batch_candidate_features(articles, history, popularity, by_id, vectorizer, rows, matrix)
        ranker = _load_ranker() if use_ranker else None
        scores = ranker.predict(np.asarray(features, dtype=float)) if ranker is not None else [rank_score(row) for row in features]
        scored = [({**article, "reason": _reason(features[index], article, live=bool(article.get("url")))}, float(scores[index]))
                  for index, article in enumerate(articles)]
    scored.sort(key=lambda pair: (pair[1], pair[0]["id"]), reverse=True)
    return [item for item, _ in scored[:limit]]


def _reason(features: list[float], article: dict, live: bool = False) -> str:
    if features[2] >= 0.3:
        return f"Because you read {article['category'].lower()} stories"
    if features[1] > 0.02:
        return "Close to stories you read"
    return "From provider top headlines" if live else "Demo catalog popularity"
