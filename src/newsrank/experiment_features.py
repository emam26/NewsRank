"""Point-in-time feature additions for offline ranking comparisons."""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter, deque
from datetime import timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.metrics.pairwise import cosine_similarity

from .features import article_text

FEATURE_GROUP_NAMES = {
    "history_features": ("history_length", "subcategory_affinity", "recent_title_tfidf_similarity"),
    "popularity_features": ("first_seen_age_hours", "first_seen_missing", "clicks_last_1h",
                            "clicks_last_6h", "prior_smoothed_ctr"),
    "semantic_features": ("history_minilm_similarity", "recent_minilm_similarity"),
}
RECENT_HISTORY_SIZE = 10
SEMANTIC_HISTORY_SIZE = 50
CLICK_WINDOW_HOURS = (1, 6)
CTR_PRIOR_CLICKS = 1
CTR_PRIOR_IMPRESSIONS = 20
MINILM_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MINILM_REVISION = "c9745ed1d9f207416be6d2e6f8de32d1f16199bf"
MINILM_DIMENSIONS = 384


def _minilm_embeddings(article_ids: list[str], titles: list[str], cache_dir: Path, device: str) -> np.ndarray:
    # Include row identity and input text since each cache row is used by candidate and history ID.
    digest = hashlib.sha256(b"title-only-normalized-float32-v1\n")
    for article_id, title in zip(article_ids, titles):
        digest.update(json.dumps([article_id, title], ensure_ascii=False).encode("utf-8") + b"\n")
    path = cache_dir / f"all-MiniLM-L6-v2-{MINILM_REVISION}-{digest.hexdigest()}.npy"
    shape = (len(titles), MINILM_DIMENSIONS)

    def read_cache():
        try:
            cached = np.load(path, mmap_mode="r", allow_pickle=False)
        except (OSError, ValueError):
            return None
        return cached if cached.shape == shape and cached.dtype == np.float32 else None

    cached = read_cache()
    if cached is not None:
        return cached
    if not titles:
        return np.empty(shape, dtype=np.float32)

    from sentence_transformers import SentenceTransformer

    encoder = SentenceTransformer(MINILM_MODEL, revision=MINILM_REVISION, device=device)
    cache_dir.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=cache_dir, suffix=".npy", delete=False) as handle:
        temporary_path = Path(handle.name)
    try:
        output = np.lib.format.open_memmap(temporary_path, mode="w+", dtype=np.float32, shape=shape)
        try:
            for start in range(0, len(titles), 1024):
                texts = titles[start:start + 1024]
                block = encoder.encode(texts, batch_size=64, convert_to_numpy=True, normalize_embeddings=True,
                                       show_progress_bar=False)
                block[[not title.strip() for title in texts]] = 0
                output[start:start + len(texts)] = block
            output.flush()
        finally:
            del output  # Windows cannot replace a file while this memory map is open.
        try:
            os.replace(temporary_path, path)
        except PermissionError:
            cached = read_cache()
            if cached is None:
                raise
            return cached
    finally:
        temporary_path.unlink(missing_ok=True)
    return np.load(path, mmap_mode="r", allow_pickle=False)


def _recent_title_similarity(article_rows, recent_rows, matrix, document_frequency, document_count):
    if not article_rows or not recent_rows:
        return np.zeros(len(article_rows), dtype=np.float32)
    candidates = matrix[article_rows]
    recent = matrix[recent_rows]
    # A sum has the same direction as a mean for cosine. Keep the profile sparse.
    profile = csr_matrix((recent.data, recent.indices, [0, recent.nnz]), shape=(1, matrix.shape[1]))
    profile.sum_duplicates()
    for vectors in (candidates, profile):
        vectors.data *= np.log((1 + document_count) / (1 + document_frequency[vectors.indices])) + 1
    return cosine_similarity(candidates, profile).ravel()


class ExperimentFeatures:
    """Reuse frozen title embeddings and reset impression state for each chronological pass."""

    def __init__(self, all_news, cache_dir: Path, device: str = "cpu"):
        records = {str(row["id"]): row for row in all_news.to_dict("records")}
        self._embedding_rows = {article_id: index for index, article_id in enumerate(records)}
        self._subcategories = {article_id: str(row.get("subcategory", "")).strip().lower()
                               for article_id, row in records.items()}
        self._embeddings = _minilm_embeddings(list(records), [article_text(row) for row in records.values()],
                                              Path(cache_dir), device)
        self.reset()

    def reset(self):
        self._first_seen = {}
        self._exposures = Counter()
        self._clicks = Counter()
        self._windows = [(timedelta(hours=hours), deque(), Counter()) for hours in CLICK_WINDOW_HOURS]

    def advance(self, timestamp):
        for duration, events, counts in self._windows:
            cutoff = timestamp - duration
            while events and events[0][0] < cutoff:
                _, article_id = events.popleft()
                counts[article_id] -= 1
                if not counts[article_id]:
                    del counts[article_id]

    def observe(self, timestamp, article_ids, clicked):
        # First seen is an impression-based availability proxy. Count each candidate once per impression.
        for article_id in dict.fromkeys(article_ids):
            self._first_seen.setdefault(article_id, timestamp)
            self._exposures[article_id] += 1
        for article_id in clicked:
            self._clicks[article_id] += 1
            for _, events, counts in self._windows:
                events.append((timestamp, article_id))
                counts[article_id] += 1

    def features(self, timestamp, article_ids, history, row_by_id, matrix, document_frequency, document_count):
        recent_history = history[-RECENT_HISTORY_SIZE:]
        recent_similarities = _recent_title_similarity(
            [row_by_id[item] for item in article_ids], [row_by_id[item] for item in recent_history if item in row_by_id],
            matrix, document_frequency, document_count,
        )
        subcategories = Counter(self._subcategories.get(item, "") for item in history)
        subcategories.pop("", None)
        known_count = sum(subcategories.values())
        history_features = np.empty((len(article_ids), len(FEATURE_GROUP_NAMES["history_features"])), dtype=np.float32)
        history_features[:, 0] = len(history)
        history_features[:, 1] = [subcategories[self._subcategories[item]] / known_count if known_count else 0
                                  for item in article_ids]
        history_features[:, 2] = recent_similarities

        popularity_features = np.empty((len(article_ids), len(FEATURE_GROUP_NAMES["popularity_features"])), dtype=np.float32)
        hourly_clicks, six_hour_clicks = (counts for _, _, counts in self._windows)
        for index, item in enumerate(article_ids):
            first_seen = self._first_seen.get(item)
            age = (timestamp - first_seen).total_seconds() / 3600 if first_seen is not None else 0.0
            smoothed_ctr = (self._clicks[item] + CTR_PRIOR_CLICKS) / (self._exposures[item] + CTR_PRIOR_IMPRESSIONS)
            popularity_features[index] = age, first_seen is None, hourly_clicks[item], six_hour_clicks[item], smoothed_ctr

        profiles = np.zeros((len(FEATURE_GROUP_NAMES["semantic_features"]), MINILM_DIMENSIONS), dtype=np.float32)
        for index, items in enumerate((history[-SEMANTIC_HISTORY_SIZE:], recent_history)):
            history_rows = [self._embedding_rows[item] for item in items if item in self._embedding_rows]
            if history_rows:
                profile = self._embeddings[history_rows].mean(axis=0)
                norm = np.linalg.norm(profile)
                if norm:
                    profiles[index] = profile / norm
        semantic_features = self._embeddings[[self._embedding_rows[item] for item in article_ids]] @ profiles.T
        return {
            "history_features": history_features,
            "popularity_features": popularity_features,
            "semantic_features": semantic_features,
        }
