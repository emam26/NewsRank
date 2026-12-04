from __future__ import annotations

import hashlib
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

from .features import FEATURE_CONTRACT_VERSION, FEATURE_NAMES, article_text, batch_candidate_features, make_vectorizer, rank_score

ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = ROOT / "artifacts" / "ranker.txt"
MODEL_MANIFEST_PATH = ROOT / "artifacts" / "ranker_manifest.json"
TOPIC_PREFERENCE_BOOST = 0.3
_MODEL_LOAD_STATE = {"status": "not_checked", "reason": None, "artifact_id": None}


class ArtifactError(ValueError):
    pass


def load_catalog() -> list[dict]:
    return json.loads((Path(__file__).with_name("sample_articles.json")).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _load_ranker():
    if str(_MODEL_LOAD_STATE.get("reason", "")).startswith("prediction_error:"):
        return None
    _MODEL_LOAD_STATE.update(status="missing", reason="artifact_missing")
    if not MODEL_PATH.is_file() or not MODEL_MANIFEST_PATH.is_file():
        return None
    try:
        manifest = json.loads(MODEL_MANIFEST_PATH.read_text(encoding="utf-8"))
        if manifest.get("schema_version") != 1 or manifest.get("format") != "lightgbm_text" or manifest.get("model_file") != MODEL_PATH.name:
            raise ArtifactError("unsupported_manifest")
        if manifest.get("feature_contract_version") != FEATURE_CONTRACT_VERSION:
            raise ArtifactError("feature_contract_mismatch")
        if manifest.get("features") != list(FEATURE_NAMES):
            raise ArtifactError("feature_schema_mismatch")
        digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
        if digest != manifest.get("sha256") or digest != manifest.get("artifact_id"):
            raise ArtifactError("artifact_checksum_mismatch")
        from lightgbm import Booster

        model = Booster(model_file=str(MODEL_PATH))
        if model.num_feature() != len(FEATURE_NAMES):
            raise ArtifactError("artifact_feature_count_mismatch")
        _MODEL_LOAD_STATE.update(status="loaded", reason=None, artifact_id=digest)
        return model
    except ArtifactError as exc:
        _MODEL_LOAD_STATE.update(status="invalid", reason=str(exc), artifact_id=None)
        return None
    except (OSError, ValueError, TypeError, KeyError) as exc:
        _MODEL_LOAD_STATE.update(status="invalid", reason=f"load_error:{type(exc).__name__}", artifact_id=None)
        return None
    except Exception as exc:
        _MODEL_LOAD_STATE.update(status="invalid", reason=f"load_error:{type(exc).__name__}", artifact_id=None)
        return None


def get_ranker_status() -> dict:
    """Load and report the validated local artifact state without unpickling files."""
    _load_ranker()
    return {
        **_MODEL_LOAD_STATE,
        "artifact": MODEL_PATH.name,
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "live_ranker_enabled": False,
        "live_ranker_reason": "live-domain qualification has not been completed",
    }


def rank_articles(
    articles: list[dict],
    history: list[str],
    limit: int,
    trending: bool = False,
    history_articles: list[dict] | None = None,
    preserve_source_order: bool = False,
    use_ranker: bool = True,
    preferred_categories: set[str] | None = None,
) -> list[dict]:
    if not articles or limit <= 0:
        return []
    all_articles = list({article["id"]: article for article in [*(history_articles or []), *articles]}.values())
    by_id = {article["id"]: article for article in all_articles}
    vectorizer, rows = make_vectorizer(all_articles)
    matrix = vectorizer.transform([article_text(article) for article in all_articles])
    popularity = Counter({a["id"]: float(a.get("popularity", 0)) for a in articles})
    for item in history:
        popularity[item] += 1
    diagnostic_features: dict[str, list[float]] = {}
    if preserve_source_order:
        ordered = sorted(articles, key=lambda article: article.get("provider_rank", 0))
        scored = [({**article, "reason": "Top headline from the news provider"}, -index / max(1, len(ordered)))
                  for index, article in enumerate(ordered)]
    elif trending or not history:
        scored = [({**article, "reason": "Demo popularity score"}, popularity[article["id"]]) for article in articles]
    else:
        features = batch_candidate_features(articles, history, popularity, by_id, vectorizer, rows, matrix)
        ranker = _load_ranker() if use_ranker else None
        try:
            scores = ranker.predict(np.asarray(features, dtype=float)) if ranker is not None else [rank_score(row) for row in features]
            if len(scores) != len(features) or not np.isfinite(scores).all():
                raise ValueError("invalid prediction scores")
        except Exception as exc:
            _MODEL_LOAD_STATE.update(status="invalid", reason=f"prediction_error:{type(exc).__name__}")
            _load_ranker.cache_clear()
            scores = [rank_score(row) for row in features]
        diagnostic_features = {article["id"]: row for article, row in zip(articles, features)}
        scored = [({**article, "reason": _reason(features[index], article, live=bool(article.get("url")))}, float(scores[index]))
                  for index, article in enumerate(articles)]
    if preferred_categories:
        adjusted = []
        for article, score in scored:
            matches_preference = str(article.get("category", "")).lower() in preferred_categories
            item = dict(article)
            item["ranking_preference_boost"] = TOPIC_PREFERENCE_BOOST if matches_preference else 0.0
            if matches_preference:
                score += TOPIC_PREFERENCE_BOOST
                item["reason"] = f"Matches selected {str(article.get('category', 'topic')).lower()} topic"
            adjusted.append((item, score))
        scored = adjusted
    scored.sort(key=lambda pair: (pair[1], pair[0]["id"]), reverse=True)
    result = []
    for item, score in scored[:limit]:
        item["ranking_score"] = round(float(score), 6) if not preserve_source_order or preferred_categories else None
        features = diagnostic_features.get(item["id"])
        item["ranking_features"] = dict(zip(FEATURE_NAMES, map(float, features))) if features is not None else None
        result.append(item)
    return result


def _reason(features: list[float], article: dict, live: bool = False) -> str:
    if features[2] >= 0.3:
        return f"Based on earlier interactions with {article['category'].lower()} stories in this profile"
    if features[1] > 0.02:
        return "Similar to stories in this profile’s local history"
    return "From provider top headlines" if live else "Demo catalog popularity"
