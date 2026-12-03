from newsrank.metrics import evaluate, impression_metrics, ranking_metrics


def test_metrics_use_ranked_click_position():
    ndcg, mrr = impression_metrics([0, 1], [2.0, 1.0], ["N2", "N1"])
    assert round(ndcg, 4) == 0.6309
    assert mrr == 0.5


def test_ties_have_deterministic_article_id_order():
    _, first_mrr = impression_metrics([1, 0], [0.0, 0.0], ["N2", "N1"])
    _, second_mrr = impression_metrics([0, 1], [0.0, 0.0], ["N1", "N2"])
    assert first_mrr == second_mrr == 0.5


def test_mrr_uses_the_full_impression_while_ndcg_is_at_ten():
    labels = [0] * 11 + [1]
    scores = list(range(11, -1, -1))
    ndcg, mrr = impression_metrics(labels, scores, [f"N{i:02d}" for i in range(12)])
    assert ndcg == 0.0
    assert mrr == 1 / 12


def test_comparison_metrics_include_auc_and_ndcg_at_five_and_ten():
    metrics = ranking_metrics([1, 0, 0], [3.0, 2.0, 1.0], ["N1", "N2", "N3"])

    assert metrics == {"auc": 1.0, "mrr": 1.0, "ndcg_at_5": 1.0, "ndcg_at_10": 1.0}


def test_evaluation_reports_no_click_and_auc_sample_counts():
    groups = [
        {"labels": [1, 0], "article_ids": ["N1", "N2"]},
        {"labels": [0, 0], "article_ids": ["N3", "N4"]},
    ]

    result = evaluate(groups, lambda group: [1.0, 0.0])

    assert result["impressions"] == 2
    assert result["positive_impressions"] == 1
    assert result["no_click_impressions"] == 1
    assert result["auc_impressions"] == 1
    assert result["auc"] == 1.0
    assert result["mrr"] == 1.0
