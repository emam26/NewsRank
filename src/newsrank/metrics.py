from __future__ import annotations

import math

import numpy as np
from scipy.stats import rankdata


def ranking_metrics(labels, scores, article_ids) -> dict:
    """Compute per-impression ranking metrics with deterministic score ties."""
    labels = np.asarray(labels, dtype=int)
    scores = np.asarray(scores, dtype=float)
    order = np.lexsort((np.asarray(article_ids, dtype=str), -scores))
    ranked = labels[order]
    positives = int(labels.sum())

    def ndcg(k: int) -> float | None:
        if positives == 0:
            return None
        ideal_count = min(positives, k)
        dcg = sum((2 ** int(ranked[i]) - 1) / math.log2(i + 2) for i in range(min(k, len(ranked))))
        ideal = sum(1 / math.log2(i + 2) for i in range(ideal_count))
        return dcg / ideal

    relevant = np.flatnonzero(ranked > 0)
    auc = None
    if 0 < positives < len(labels):
        # Average ranks give tied positive/negative pairs half credit.
        positive_ranks = rankdata(scores)[labels == 1].sum()
        auc = float((positive_ranks - positives * (positives + 1) / 2) / (positives * (len(labels) - positives)))
    return {
        "auc": auc,
        "mrr": 1 / (int(relevant[0]) + 1) if positives else None,
        "ndcg_at_5": ndcg(5),
        "ndcg_at_10": ndcg(10),
    }


def impression_metrics(labels, scores, article_ids, k: int = 10) -> tuple[float, float]:
    labels = np.asarray(labels, dtype=int)
    scores = np.asarray(scores, dtype=float)
    order = np.lexsort((np.asarray(article_ids, dtype=str), -scores))
    ranked = labels[order]
    relevant = np.flatnonzero(ranked > 0)
    ideal_count = min(int(labels.sum()), k)
    if ideal_count == 0:
        return 0.0, 0.0
    dcg = sum((2 ** int(ranked[i]) - 1) / math.log2(i + 2) for i in range(min(k, len(ranked))))
    ideal = sum(1 / math.log2(i + 2) for i in range(ideal_count))
    mrr = 1 / (int(relevant[0]) + 1) if len(relevant) else 0.0
    return dcg / ideal, mrr


def evaluate(groups, scorer) -> dict:
    return summarize_metrics([ranking_metrics(group["labels"], scorer(group), group["article_ids"]) for group in groups])


def summarize_metrics(values) -> dict:
    if not values:
        return {"impressions": 0, "positive_impressions": 0, "no_click_impressions": 0,
                "auc_impressions": 0, "auc": None, "mrr": None, "ndcg_at_5": None, "ndcg_at_10": None}
    positive = [value for value in values if value["ndcg_at_10"] is not None]
    auc_values = [value["auc"] for value in values if value["auc"] is not None]
    return {
        "impressions": len(values),
        "positive_impressions": len(positive),
        "no_click_impressions": len(values) - len(positive),
        "auc_impressions": len(auc_values),
        "auc": float(np.mean(auc_values)) if auc_values else None,
        "mrr": float(np.mean([value["mrr"] for value in positive])) if positive else None,
        "ndcg_at_5": float(np.mean([value["ndcg_at_5"] for value in positive])) if positive else None,
        "ndcg_at_10": float(np.mean([value["ndcg_at_10"] for value in positive])) if positive else None,
    }
