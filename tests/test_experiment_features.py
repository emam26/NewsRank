"""Regression guards for expanded offline features; no MIND or encoder download."""

import numpy as np
import pandas as pd
import pytest
from sklearn.feature_extraction.text import HashingVectorizer

from newsrank import experiment_features as ef


@pytest.fixture
def temporal_fixture(monkeypatch, tmp_path):
    news = pd.DataFrame([
        {"id": "N1", "category": "technology", "subcategory": "ai", "title": "neural ranking"},
        {"id": "N2", "category": "sports", "subcategory": "cricket", "title": "cricket match"},
        {"id": "N3", "category": "technology", "subcategory": "ai", "title": "ranking model"},
    ])

    def fake_embeddings(article_ids, titles, cache_dir, device):
        # Stable, normalized, distinct vectors; do not load MiniLM in a unit test.
        basis = {"N1": 0, "N2": 1, "N3": 2}
        vectors = np.zeros((len(article_ids), ef.MINILM_DIMENSIONS), dtype=np.float32)
        for index, article_id in enumerate(article_ids):
            vectors[index, basis[article_id]] = 1.0
        return vectors

    monkeypatch.setattr(ef, "_minilm_embeddings", fake_embeddings)
    state = ef.ExperimentFeatures(news, tmp_path)
    vectorizer = HashingVectorizer(
        stop_words="english", ngram_range=(1, 2), n_features=2**10,
        alternate_sign=False, binary=True, norm=None,
    )
    matrix = vectorizer.transform(news["title"])
    rows = {article_id: i for i, article_id in enumerate(news["id"])}

    def score(timestamp, history=()):
        return state.features(
            timestamp, ["N1", "N2", "N3"], list(history), rows, matrix,
            np.zeros(matrix.shape[1], dtype=np.int32), 0,
        )

    return news, state, score


def test_popularity_is_prior_only_and_windows_expire(temporal_fixture):
    _, state, score = temporal_fixture
    start = pd.Timestamp("2019-11-09 10:00:00")
    before = score(start)["popularity_features"]
    np.testing.assert_allclose(
        before, [[0, 1, 0, 0, 0.05]] * 3, rtol=1e-6,
    )

    # N1 occurs twice in the candidate list, but counts once for this impression.
    state.observe(start, ["N1", "N1", "N2"], {"N1"})
    one_hour = start + pd.Timedelta(hours=1)
    state.advance(one_hour)
    after = score(one_hour)["popularity_features"]
    np.testing.assert_allclose(after[0], [1, 0, 1, 1, 2 / 21], rtol=1e-6)
    np.testing.assert_allclose(after[1], [1, 0, 0, 0, 1 / 21], rtol=1e-6)
    np.testing.assert_allclose(after[2], [0, 1, 0, 0, 0.05], rtol=1e-6)

    # The existing convention includes the exact cutoff; older clicks expire.
    after_hour = one_hour + pd.Timedelta(seconds=1)
    state.advance(after_hour)
    np.testing.assert_array_equal(score(after_hour)["popularity_features"][0, 2:4], [0, 1])
    after_six_hours = start + pd.Timedelta(hours=6, seconds=1)
    state.advance(after_six_hours)
    np.testing.assert_array_equal(score(after_six_hours)["popularity_features"][0, 2:4], [0, 0])

    # Window eviction must not erase all-time first-seen or smoothed CTR state.
    assert score(after_six_hours)["popularity_features"][0, 4] == pytest.approx(2 / 21)
    state.reset()
    np.testing.assert_allclose(score(after_six_hours)["popularity_features"], before)


def test_history_and_recent_semantic_features_use_declared_history(temporal_fixture):
    _, _, score = temporal_fixture
    timestamp = pd.Timestamp("2019-11-09 10:00:00")
    cold = score(timestamp)
    np.testing.assert_array_equal(cold["history_features"], np.zeros((3, 3)))
    np.testing.assert_array_equal(cold["semantic_features"], np.zeros((3, 2)))

    # Last 50 known history items are 40 N1 and 10 N2; recent history is N2 only.
    warm = score(timestamp, ["N3"] * 5 + ["N1"] * 40 + ["N2"] * 10)
    np.testing.assert_allclose(
        warm["semantic_features"],
        [[4 / np.sqrt(17), 0], [1 / np.sqrt(17), 1], [0, 0]],
        rtol=1e-6, atol=1e-7,
    )
    np.testing.assert_array_equal(warm["history_features"][:, 0], [55, 55, 55])
    np.testing.assert_allclose(warm["history_features"][:, 1], [45 / 55, 10 / 55, 45 / 55])
    np.testing.assert_allclose(warm["history_features"][:, 2], [0, 1, 0], atol=1e-7)


def test_replay_scores_all_timestamp_ties_before_observing(temporal_fixture):
    from newsrank.pipeline import build_groups

    news, state, _ = temporal_fixture
    start = pd.Timestamp("2019-11-09 10:00:00")
    train = pd.DataFrame([
        {"timestamp": start, "impression_id": "1", "user_id": "U1",
         "history": "", "parsed_impressions": [("N1", 1), ("N2", 0)]},
        {"timestamp": start, "impression_id": "2", "user_id": "U2",
         "history": "", "parsed_impressions": [("N1", 0), ("N2", 1)]},
    ])
    later = pd.DataFrame([
        {"timestamp": start + pd.Timedelta(seconds=1), "impression_id": "3", "user_id": "U1",
         "history": "N1", "parsed_impressions": [("N1", 0), ("N2", 1)]},
    ])

    groups, _, _ = build_groups(train, later, news, experiment_features=state)
    for group in groups["train"]:
        np.testing.assert_allclose(
            group["popularity_features"], [[0, 1, 0, 0, 0.05]] * 2, rtol=1e-6,
        )
    observed = groups["validation"][0]["popularity_features"]
    np.testing.assert_allclose(
        observed, [[1 / 3600, 0, 1, 1, 2 / 22]] * 2, rtol=1e-6,
    )

    # Labels from the impression being scored cannot change any of its inputs.
    changed = later.copy()
    changed.at[0, "parsed_impressions"] = [("N1", 1), ("N2", 0)]
    rerun, _, _ = build_groups(train, changed, news, experiment_features=state)
    for split in ("train", "validation"):
        for original, revised in zip(groups[split], rerun[split], strict=True):
            for key in ("features", *ef.FEATURE_GROUP_NAMES):
                np.testing.assert_array_equal(original[key], revised[key])
