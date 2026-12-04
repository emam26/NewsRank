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
    "Point-in-time hashing and IDF are unavailable in live serving.",
    "Global candidate impressions and MIND-equivalent clicks are unavailable; viewport, preview and publisher events differ.",
    "First observed candidate time is not publisher publication time.",
    "Live categories, history ordering, truncation and duplicate interactions lack validated MIND parity.",
)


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
