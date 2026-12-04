"""Synthetic parity only: no live state or deployment qualification is implied."""
import numpy as np
import pandas as pd
import pytest
from sklearn.feature_extraction.text import HashingVectorizer, TfidfVectorizer

from newsrank import experiment_features as ef, pipeline, recommender
from newsrank.lightweight_contract import FEATURES, assemble, compute_features


def test_replay_and_explicit_prior_state_match(monkeypatch, tmp_path):
    news = pd.DataFrame([
        {"id": "N1", "category": "tech", "subcategory": "ai", "title": "neural ranking"},
        {"id": "N2", "category": "sport", "subcategory": "ball", "title": "cricket match"},
    ])
    monkeypatch.setattr(ef, "_minilm_embeddings", lambda ids, titles, cache, device: np.zeros((len(ids), ef.MINILM_DIMENSIONS), dtype=np.float32))
    state = ef.ExperimentFeatures(news, tmp_path)
    t = pd.Timestamp("2019-11-09 10:00:00")
    def event(timestamp, ident, history, clicks):
        return {"timestamp": timestamp, "impression_id": ident, "user_id": "U1", "history": history,
                "parsed_impressions": clicks}
    train = pd.DataFrame([
        event(t, "1", "", [("N1", 1), ("N2", 0)]),
        event(t, "2", "", [("N1", 0), ("N2", 1)]),
    ])
    validation = pd.DataFrame([event(t + pd.Timedelta(hours=1), "3", "N1", [("N1", 0), ("N2", 1)])])
    groups, _, vectorizer = pipeline.build_groups(train, validation, news, experiment_features=state)
    articles = {row["id"]: row for row in news.to_dict("records")}
    rows = {item: i for i, item in enumerate(articles)}
    matrix = vectorizer.transform([row["title"] for row in articles.values()])
    df = np.asarray((matrix > 0).sum(axis=0)).ravel()
    prior = {item: {"first_seen": t, "clicks_1h": 1, "clicks_6h": 1,
                    "clicks_24h": 1, "clicks": 1, "impressions": 2} for item in articles}
    explicit = compute_features(list(articles.values()), ["N1"], t + pd.Timedelta(hours=1),
                                articles=articles, row_by_id=rows, matrix=matrix, vectorizer=vectorizer,
                                document_frequency=df, document_count=2, prior=prior)
    observed = groups["validation"][0]
    np.testing.assert_allclose(explicit, assemble(observed["features"], observed["popularity_features"]), rtol=1e-6)
    assert FEATURES == ("recent_popularity", "content_similarity", "category_interest", "first_seen_age_hours",
                        "first_seen_missing", "clicks_last_1h", "clicks_last_6h", "prior_smoothed_ctr")
    np.testing.assert_allclose(explicit[0], [np.log(2), 1, 1, 1, 0, 1, 1, 2 / 22], rtol=1e-6)
    for group in groups["train"]:
        np.testing.assert_allclose(group["popularity_features"], [[0, 1, 0, 0, .05]] * 2)
    cold = compute_features(list(articles.values()), [], t + pd.Timedelta(hours=1), articles=articles,
                            row_by_id=rows, matrix=matrix, vectorizer=vectorizer,
                            document_frequency=df, document_count=2, prior=prior)
    np.testing.assert_array_equal(cold[:, 1:3], np.zeros((2, 2)))
    with pytest.raises(ValueError, match="missing"):
        compute_features([{"id": "unknown"}], [], t, articles=articles, row_by_id=rows, matrix=matrix,
                         vectorizer=vectorizer, document_frequency=df, document_count=2, prior=prior)
    with pytest.raises(ValueError, match="hashing"):
        compute_features(list(articles.values()), [], t, articles=articles, row_by_id=rows, matrix=matrix,
                         vectorizer=TfidfVectorizer(), document_frequency=df, document_count=2, prior=prior)


def test_invalid_prediction_uses_heuristic(monkeypatch):
    class Broken:
        def predict(self, features):
            return [float("nan")] * len(features)
    monkeypatch.setattr(recommender, "_MODEL_LOAD_STATE", {"status": "not_checked", "reason": None, "artifact_id": None})
    monkeypatch.setattr(recommender, "_load_ranker", lambda: Broken())
    # Restore the cache interface used when prediction fails.
    recommender._load_ranker.cache_clear = lambda: None
    articles = [{"id": "a", "title": "one story", "category": "tech"},
                {"id": "b", "title": "another story", "category": "sport"}]
    result = recommender.rank_articles(articles, ["a"], 2)
    assert len(result) == 2
    assert all(np.isfinite(item["ranking_score"]) for item in result)
