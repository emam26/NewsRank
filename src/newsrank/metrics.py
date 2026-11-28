from __future__ import annotations

import math

import numpy as np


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
    if not groups:
        return {"impressions": 0, "ndcg_at_10": None, "mrr": None}
    values = [impression_metrics(group["labels"], scorer(group), group["article_ids"]) for group in groups]
    return {
        "impressions": len(values),
        "ndcg_at_10": float(np.mean([value[0] for value in values])),
        "mrr": float(np.mean([value[1] for value in values])),
    }
