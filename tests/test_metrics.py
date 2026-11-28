from newsrank.metrics import impression_metrics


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
