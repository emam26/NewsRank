"""Synthetic retrieval checks; no licensed dataset or model download."""
from collections import Counter

import numpy as np
import pandas as pd
import pytest
from sklearn.feature_extraction.text import HashingVectorizer

from newsrank import pipeline
from newsrank.retrieval_comparison import (
    ALL_METHODS, LEGACY, MATCHED, METHODS, RetrievalComparison, rank_candidates, run,
)


def _catalog():
    articles = {
        "A": {"id": "A", "title": "cricket match", "category": "sports"},
        "B": {"id": "B", "title": "semiconductor design", "category": "technology"},
        "C": {"id": "C", "title": "space telescope", "category": "science"},
        "D": {"id": "D", "title": "cricket match", "category": "sports"},
        "F": {"id": "F", "title": "cricket match", "category": "sports"},
    }
    rows = {item: i for i, item in enumerate(articles)}
    vectorizer = HashingVectorizer(stop_words="english", ngram_range=(1, 2),
                                   n_features=1024, alternate_sign=False, binary=True, norm=None)
    matrix = vectorizer.transform([item["title"] for item in articles.values()])
    embeddings = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 0, 0], [1, 0, 0]],
                          dtype=np.float32)
    return articles, rows, vectorizer, matrix, embeddings


def test_candidate_policies_share_eligibility_and_budget():
    articles, rows, vectorizer, matrix, embeddings = _catalog()
    seen = {"A", "B", "C", "D"}
    popularity = Counter({"B": 10, "C": 5, "A": 1, "F": 1000})
    rankings = rank_candidates(seen, ["D"], popularity, matrix, rows, vectorizer,
                               articles, np.zeros(matrix.shape[1]), 0, embeddings, k=2)
    assert set(rankings) == set(METHODS)
    for items in rankings.values():
        assert len(items) == len(set(items)) == 2
        assert set(items) <= seen
    assert rankings["popularity"] == ["B", "C"]
    assert rankings["lexical"] == ["A", "D"]
    assert rankings["semantic"] == ["A", "D"]
    assert rankings[MATCHED] == ["B", "A"]


@pytest.mark.parametrize("history", [[], ["missing"]])
def test_cold_start_falls_back_to_popularity(history):
    articles, rows, vectorizer, matrix, embeddings = _catalog()
    rankings = rank_candidates({"A", "B", "C"}, history, Counter({"B": 4}),
                               matrix, rows, vectorizer, articles,
                               np.zeros(matrix.shape[1]), 0, embeddings)
    assert all(items == ["B", "A", "C"] for items in rankings.values())


def test_replay_observer_excludes_same_timestamp_and_future_candidates():
    articles, _, _, _, embeddings = _catalog()
    start = pd.Timestamp("2019-11-09 10:00:00")
    train = pd.DataFrame([
        {"timestamp": start, "impression_id": "1", "user_id": "U1", "history": "",
         "parsed_impressions": [("A", 1), ("B", 0)]},
    ])
    validation = pd.DataFrame([
        {"timestamp": start + pd.Timedelta(seconds=1), "impression_id": "2",
         "user_id": "U1", "history": "A", "parsed_impressions": [("A", 1), ("F", 1)]},
        {"timestamp": start + pd.Timedelta(seconds=1), "impression_id": "3",
         "user_id": "U2", "history": "", "parsed_impressions": [("F", 1), ("C", 0)]},
    ])
    comparison = RetrievalComparison(embeddings)
    _, legacy, _ = pipeline.build_groups(train, validation, pd.DataFrame(list(articles.values())),
                                         retrieval_observer=comparison)
    report = comparison.report()
    assert set(report["methods"]) == set(ALL_METHODS)
    assert report["sampled_impressions"] == 2
    assert all(row["pool_size"] == 2 for row in comparison.records)
    for metrics in report["methods"].values():
        assert metrics["eligible_clicked_items"] == 1
        assert metrics["clicked_items"] == 3
        assert metrics["micro_recall_at_100_eligible"] == 1
        assert metrics["recall_at_100_all_clicked"] == pytest.approx(1 / 3)
        assert metrics["mean_candidates_returned"] == 2
    assert report["methods"][LEGACY]["micro_recall_at_100_eligible"] == legacy["clicked_item_recall_at_100"]


def test_no_eligible_clicks_reports_undefined_conditional_recall():
    articles, rows, vectorizer, matrix, embeddings = _catalog()
    comparison = RetrievalComparison(embeddings)
    comparison({"user_id": "U", "timestamp": "2019-11-09", "history": [],
                "article_ids": ["F"], "labels": [1]}, {"A"}, Counter(),
               matrix, rows, vectorizer, articles, np.zeros(matrix.shape[1]), 0, {"A"})
    metrics = comparison.report()["methods"]["popularity"]
    assert metrics["micro_recall_at_100_eligible"] is None
    assert metrics["macro_recall_at_100_eligible"] is None
    assert metrics["recall_at_100_all_clicked"] == 0


def test_license_confirmation_required():
    with pytest.raises(ValueError, match="accept Microsoft's research license"):
        run()
