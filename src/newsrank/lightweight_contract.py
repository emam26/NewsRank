"""Offline contract for the unqualified eight-feature research candidate.

Live state currently cannot supply this contract. Callers must not substitute
request-local counts, viewport events, or publisher timestamps for MIND state.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

FEATURES = ("recent_popularity", "content_similarity", "category_interest",
            "first_seen_age_hours", "first_seen_missing", "clicks_last_1h",
            "clicks_last_6h", "prior_smoothed_ctr")
VERSION = "newsrank-mind-popularity-v1"
LIVE_QUALIFIED = False

DEFINITIONS = {
    "recent_popularity": "log1p global prior clicks in [t-24h,t); absent=0",
    "content_similarity": "title cosine with history using fixed hashing and strictly prior candidate IDF; empty history=0",
    "category_interest": "fraction of known history in candidate category; empty history=0",
    "first_seen_age_hours": "hours since first prior candidate impression; unseen=0 with missing flag=1",
    "first_seen_missing": "1 if no strictly prior candidate impression, else 0",
    "clicks_last_1h": "global prior candidate clicks in [t-1h,t); absent=0",
    "clicks_last_6h": "global prior candidate clicks in [t-6h,t); absent=0",
    "prior_smoothed_ctr": "(prior candidate clicks+1)/(prior candidate impressions+20); unseen=0.05",
}
LIVE_BLOCKERS = (
    "Text similarity uses a fixed hashing vocabulary and IDF updated from strictly earlier MIND candidates; serving uses request-local TF-IDF.",
    "Popularity is global prior MIND click history; serving only has local profile events, and preview opens/publisher clicks are not MIND clicks.",
    "CTR uses candidate impressions as its denominator; serving records feed impressions and viewport exposures with different meanings.",
    "First-seen candidate availability is not publisher publication time.",
    "MIND categories and live provider categories have not been aligned and validated.",
    "MIND history ordering, full-history use, and duplicate handling are not yet equivalent to the serving history window and event stream.",
)

FEATURE_SPECS = {
    "recent_popularity": {
        "source": "MIND candidate clicks observed strictly before the current impression",
        "formula": "log(1 + number of clicks for this article in [t-24h, t))",
        "window": "24 hours; the current impression and all same-timestamp impressions are excluded",
        "missing": "0 when no earlier clicks are observed",
        "required_state": "global article click timestamps from earlier MIND impressions",
    },
    "content_similarity": {
        "source": "candidate title and the reader's pre-impression clicked-news history",
        "formula": "cosine similarity between title vectors using fixed hashing and point-in-time IDF",
        "window": "all available history in the MIND behavior row; IDF counts strictly earlier candidate impressions",
        "missing": "0 for empty or unknown history",
        "required_state": "history article titles, fixed hashing vectorizer, earlier-candidate document frequencies",
    },
    "category_interest": {
        "source": "MIND category labels for the candidate and known history articles",
        "formula": "count of known history items in the candidate category / count of known history items",
        "window": "the full pre-impression history; repeated history IDs count as repeated entries",
        "missing": "0 when no history item has a known category",
        "required_state": "MIND category taxonomy and ordered pre-impression history",
    },
    "first_seen_age_hours": {
        "source": "first earlier MIND impression containing the candidate",
        "formula": "(t - first_seen_timestamp) in hours",
        "window": "strictly earlier impressions; timestamp ties are unavailable at the current impression",
        "missing": "0 when unseen, paired with first_seen_missing=1",
        "required_state": "chronological candidate-impression timestamps",
    },
    "first_seen_missing": {
        "source": "whether the candidate was present in any earlier MIND impression",
        "formula": "1 when no first-seen timestamp exists, otherwise 0",
        "window": "strictly earlier impressions",
        "missing": "always 0 or 1; unseen candidates are 1",
        "required_state": "chronological candidate-impression timestamps",
    },
    "clicks_last_1h": {
        "source": "global MIND candidate clicks observed strictly before the current impression",
        "formula": "number of clicks for this article in [t-1h, t)",
        "window": "1 hour; click events exactly at the left boundary are included",
        "missing": "0 when no earlier click is observed",
        "required_state": "global article click timestamps from earlier MIND impressions",
    },
    "clicks_last_6h": {
        "source": "global MIND candidate clicks observed strictly before the current impression",
        "formula": "number of clicks for this article in [t-6h, t)",
        "window": "6 hours; click events exactly at the left boundary are included",
        "missing": "0 when no earlier click is observed",
        "required_state": "global article click timestamps from earlier MIND impressions",
    },
    "prior_smoothed_ctr": {
        "source": "global MIND clicks and candidate impressions observed strictly before the current impression",
        "formula": "(prior candidate clicks + 1) / (prior candidate impressions + 20)",
        "window": "all earlier impressions; current and same-timestamp impressions are excluded",
        "missing": "0.05 when no prior candidate impression exists",
        "required_state": "global candidate-impression and click counts from earlier MIND impressions",
    },
}


def popularity_row(timestamp, first_seen, clicks_1h, clicks_6h, clicks, impressions):
    """Compute the five additional values from explicitly supplied prior state."""
    counts = np.asarray([clicks_1h, clicks_6h, clicks, impressions], dtype=float)
    if not np.isfinite(counts).all() or (counts < 0).any() or clicks > impressions:
        raise ValueError("invalid prior counts")
    age = (timestamp - first_seen).total_seconds() / 3600 if first_seen is not None else 0.0
    if not np.isfinite(age) or age < 0:
        raise ValueError("invalid first observed time")
    return age, first_seen is None, clicks_1h, clicks_6h, (clicks + 1) / (impressions + 20)


def assemble(base, popularity):
    """Combine already computed point-in-time blocks; reject missing or invalid data."""
    base = np.asarray(base, dtype=float)
    popularity = np.asarray(popularity, dtype=float)
    if base.ndim != 2 or base.shape[1] != 3 or popularity.shape != (len(base), 5):
        raise ValueError("incompatible feature blocks")
    result = np.concatenate((base, popularity), axis=1)
    if not np.isfinite(result).all():
        raise ValueError("non-finite feature values")
    return result


def compute_features(candidates, history, timestamp, *, articles, row_by_id, matrix,
                     vectorizer, document_frequency, document_count, prior):
    """Compute research features from a complete, strictly prior state snapshot.

    This interface is intentionally not wired to live serving: the caller must
    supply historical candidate impressions and MIND-equivalent click counts.
    """
    from sklearn.feature_extraction.text import HashingVectorizer
    from .features import batch_candidate_features

    if not isinstance(vectorizer, HashingVectorizer) or document_count < 0:
        raise ValueError("point-in-time hashing state required")
    df = np.asarray(document_frequency)
    if df.ndim != 1 or len(df) != matrix.shape[1] or not np.isfinite(df).all() or (df < 0).any() or (df > document_count).any():
        raise ValueError("invalid document frequencies")
    ids = [str(item.get("id", "")) for item in candidates]
    if any(item not in articles or item not in row_by_id or item not in prior for item in ids):
        raise ValueError("candidate metadata or prior state missing")
    popularity = {}
    additional = []
    for item in ids:
        state = prior[item]
        count = state["clicks_24h"]
        if not np.isfinite(count) or count < 0:
            raise ValueError("invalid 24-hour clicks")
        popularity[item] = count
        additional.append(popularity_row(timestamp, state["first_seen"], state["clicks_1h"],
                                         state["clicks_6h"], state["clicks"], state["impressions"]))
    base = batch_candidate_features(candidates, history, popularity, articles, vectorizer,
                                    row_by_id, matrix, df, document_count)
    return assemble(base, additional)


def load_native_artifact(model_path: Path, manifest_path: Path):
    """Load a trusted local native artifact only after validating its manifest."""
    model_path, manifest_path = Path(model_path), Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (manifest.get("schema_version") != 1 or manifest.get("format") != "lightgbm_text"
            or manifest.get("model_file") != model_path.name or manifest.get("features") != list(FEATURES)
            or manifest.get("feature_contract_version") != VERSION):
        raise ValueError("incompatible manifest")
    for field in ("training_provenance", "data_scope", "license_constraints", "model_role", "qualification_status"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"missing {field}")
    if manifest["qualification_status"] != "experimental_unqualified":
        raise ValueError("unexpected qualification status")
    digest = hashlib.sha256(model_path.read_bytes()).hexdigest()
    if digest != manifest.get("sha256"):
        raise ValueError("artifact checksum mismatch")
    from lightgbm import Booster
    model = Booster(model_file=str(model_path))
    if model.num_feature() != len(FEATURES) or model.feature_name() != list(FEATURES):
        raise ValueError("artifact feature schema mismatch")
    return model
