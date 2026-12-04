"""Bounded local shadow comparison; never changes the active ranking."""
from __future__ import annotations

from time import perf_counter

import numpy as np

from .lightweight_contract import FEATURES, VERSION

MAX_CANDIDATES = 100


def compare_shadow(active_scores, features, predict, *, enabled=False, model_version=None,
                   contract_version=None, compatible=False, has_history=False, k=10):
    """Return aggregate diagnostics only; the caller owns active feed ordering.

    Explicit compatibility is required after the caller validates the local model
    and establishes real point-in-time feature state. No article IDs or scores are
    retained or returned. The caller must run this off the request path.
    """
    if not enabled:
        return {"status": "disabled"}
    if not compatible or predict is None or not model_version or contract_version != VERSION or not has_history:
        return {"status": "unavailable", "reason": "model_or_feature_state_unqualified"}
    try:
        active = np.asarray(active_scores, dtype=float)
        x = np.asarray(features, dtype=float)
        if (active.ndim != 1 or not 0 < len(active) <= MAX_CANDIDATES or
                x.shape != (len(active), len(FEATURES)) or not np.isfinite(active).all() or
                not np.isfinite(x).all() or k < 1):
            return {"status": "unavailable", "reason": "invalid_inputs"}
        start = perf_counter()
        shadow = np.asarray(predict(x), dtype=float)
        elapsed = perf_counter() - start
        if shadow.shape != active.shape or not np.isfinite(shadow).all():
            return {"status": "unavailable", "reason": "invalid_prediction"}
        # Stable sorting makes the incoming candidate order the shared tie-break.
        a = np.argsort(-active, kind="stable")
        b = np.argsort(-shadow, kind="stable")
        size = min(k, len(active))
        ranks_a = np.empty(len(active), dtype=int)
        ranks_b = np.empty(len(active), dtype=int)
        ranks_a[a] = np.arange(len(active))
        ranks_b[b] = np.arange(len(active))
        return {"status": "compared", "model_version": model_version,
                "feature_contract_version": contract_version, "candidate_count": len(active),
                "top_k": size, "top_k_overlap": len(set(a[:size]) & set(b[:size])) / size,
                "mean_absolute_rank_change": float(np.abs(ranks_a - ranks_b).mean()),
                "prediction_seconds": elapsed, "feature_missing_count": 0}
    except Exception:
        return {"status": "unavailable", "reason": "prediction_failed"}
