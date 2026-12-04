"""MIND-small ingestion, temporal ranking evaluation, and artifact export."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import platform
import subprocess
import zipfile
from collections import Counter, deque
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from lightgbm import LGBMRanker
from sklearn.feature_extraction.text import HashingVectorizer

from .features import FEATURE_CONTRACT, FEATURE_CONTRACT_VERSION, FEATURE_NAMES, article_text, batch_candidate_features
from .metrics import evaluate

if TYPE_CHECKING:
    from .experiment_features import ExperimentFeatures

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
NEWS_COLUMNS = ["id", "category", "subcategory", "title", "abstract", "url", "title_entities", "abstract_entities"]
BEHAVIOR_COLUMNS = ["impression_id", "user_id", "timestamp", "history", "impressions"]


def parse_impressions(value: str) -> list[tuple[str, int]]:
    items = []
    for token in str(value).split():
        article_id, label = token.rsplit("-", 1)
        if label not in {"0", "1"}:
            raise ValueError(f"Unexpected click label in {token!r}")
        items.append((article_id, int(label)))
    return items


def read_split(folder: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    news_path, behavior_path = folder / "news.tsv", folder / "behaviors.tsv"
    if not news_path.exists() or not behavior_path.exists():
        raise FileNotFoundError(f"Expected news.tsv and behaviors.tsv in {folder}")
    news = pd.read_csv(news_path, sep="\t", names=NEWS_COLUMNS, dtype=str, keep_default_na=False)
    behaviors = pd.read_csv(behavior_path, sep="\t", names=BEHAVIOR_COLUMNS, dtype=str, keep_default_na=False)
    behaviors["timestamp"] = pd.to_datetime(behaviors["timestamp"], format="%m/%d/%Y %I:%M:%S %p", errors="coerce")
    if behaviors["timestamp"].isna().any():
        raise ValueError(f"{behavior_path} contains invalid timestamps")
    if news["id"].duplicated().any() or behaviors["impression_id"].duplicated().any():
        raise ValueError(f"Duplicate article or impression IDs in {folder}")
    behaviors["parsed_impressions"] = behaviors["impressions"].map(parse_impressions)
    return news, behaviors.sort_values(["timestamp", "impression_id"], kind="stable").reset_index(drop=True)


def ingest() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    train_news, train = read_split(DATA / "raw" / "train")
    valid_news, valid = read_split(DATA / "raw" / "validation")
    all_news = pd.concat([train_news, valid_news]).drop_duplicates("id", keep="first").reset_index(drop=True)
    known = set(all_news["id"])
    missing = sum(item not in known for rows in train["parsed_impressions"] for item, _ in rows)
    missing += sum(item not in known for rows in valid["parsed_impressions"] for item, _ in rows)
    if missing:
        raise ValueError(f"{missing} candidate references do not join to news.tsv")
    output = DATA / "processed" / "v1"
    output.mkdir(parents=True, exist_ok=True)
    all_news.to_parquet(output / "news.parquet", index=False)
    train.drop(columns="parsed_impressions").to_parquet(output / "train_behaviors.parquet", index=False)
    valid.drop(columns="parsed_impressions").to_parquet(output / "validation_behaviors.parquet", index=False)
    return train_news, all_news, train, valid


def _clicks(group) -> set[str]:
    return {article_id for article_id, label in zip(group["article_ids"], group["labels"]) if label == 1}


def _evenly_spaced_positions(count: int, limit: int = 1000) -> set[int]:
    sample_size = min(count, limit)
    if sample_size == 0:
        return set()
    return set(np.linspace(0, count - 1, num=sample_size, dtype=int).tolist())


def _retrieve(seen: set[str], history: list[str], popularity: Counter, matrix, row_by_id: dict[str, int],
              vectorizer, articles, document_frequency: np.ndarray, document_count: int) -> set[str]:
    popular = sorted(seen, key=lambda item: (-popularity[item], item))[:75]
    similar: list[str] = []
    popular_set = set(popular)
    available = sorted(item for item in seen if item in row_by_id and item not in popular_set)
    if history and available:
        features = batch_candidate_features([articles[item] for item in available], history, {}, articles,
                                            vectorizer, row_by_id, matrix, document_frequency, document_count)
        scores = np.asarray([row[1] for row in features])
        take = min(25, len(available))
        order = np.argsort(-scores, kind="stable")[:take]
        similar = [available[index] for index in order]
    return set(popular) | set(similar)


def build_groups(train: pd.DataFrame, validation: pd.DataFrame, all_news: pd.DataFrame,
                 experiment_features: ExperimentFeatures | None = None, *, retrieval_observer=None):
    # Hashing has no corpus fit; online IDF below only uses strictly earlier articles.
    text_vectorizer = HashingVectorizer(stop_words="english", ngram_range=(1, 2), n_features=2**18,
                                        alternate_sign=False, binary=True, norm=None)
    articles = {str(row["id"]): row for row in all_news.to_dict("records")}
    all_records = list(articles.values())
    row_by_id = {str(row["id"]): index for index, row in enumerate(all_records)}
    matrix = text_vectorizer.transform([article_text(row) for row in all_records])
    events = []
    for split_name, frame in (("train", train), ("validation", validation)):
        for row in frame.itertuples(index=False):
            events.append((row.timestamp, split_name, row))
    events.sort(key=lambda event: (event[0], str(event[2].impression_id)))
    recent = Counter()
    click_window = deque()
    seen: set[str] = set()
    document_frequency = np.zeros(matrix.shape[1], dtype=np.int32)
    document_count = 0
    groups_by_split = {"train": [], "validation": []}
    retrieval_total = retrieval_eligible = retrieval_hit = 0
    retrieval_clicks = 0
    validation_positions = [index for index, event in enumerate(events) if event[1] == "validation"]
    retrieval_sample = _evenly_spaced_positions(len(validation_positions))
    valid_position = 0
    cursor = 0
    window = timedelta(hours=24)
    if experiment_features is not None:
        experiment_features.reset()
    while cursor < len(events):
        timestamp = events[cursor][0]
        if experiment_features is not None:
            experiment_features.advance(timestamp)
        while click_window and click_window[0][0] < timestamp - window:
            _, article_id = click_window.popleft()
            recent[article_id] -= 1
            if recent[article_id] <= 0:
                recent.pop(article_id, None)
        end = cursor
        while end < len(events) and events[end][0] == timestamp:
            end += 1
        batch = events[cursor:end]
        built = []
        for _, split_name, row in batch:
            candidates = row.parsed_impressions
            article_ids = [item for item, _ in candidates]
            labels = [label for _, label in candidates]
            history = str(row.history).split()
            features = np.asarray(batch_candidate_features(
                [articles[item] for item in article_ids], history, recent, articles, text_vectorizer, row_by_id,
                matrix, document_frequency, document_count
            ), dtype=np.float32)
            group = {"impression_id": str(row.impression_id), "user_id": str(row.user_id), "timestamp": timestamp.isoformat(), "history": history,
                     "article_ids": article_ids, "labels": np.asarray(labels, dtype=np.int8), "features": features}
            if experiment_features is not None:
                group.update(experiment_features.features(timestamp, article_ids, history, row_by_id, matrix,
                                                          document_frequency, document_count))
            groups_by_split[split_name].append(group)
            built.append((split_name, group))
        for split_name, group in built:
            if split_name != "validation":
                continue
            if valid_position in retrieval_sample:
                retrieved = _retrieve(seen, group["history"], recent, matrix, row_by_id, text_vectorizer,
                                      articles, document_frequency, document_count)
                # Optional research observer shares the original sampled replay state.
                # It must not mutate any replay inputs.
                if retrieval_observer is not None:
                    retrieval_observer(group, seen, recent, matrix, row_by_id, text_vectorizer,
                                       articles, document_frequency, document_count, retrieved)
                clicked = _clicks(group)
                eligible = clicked & seen
                retrieval_clicks += len(clicked)
                retrieval_eligible += len(eligible)
                retrieval_hit += len(eligible & retrieved)
                retrieval_total += 1
            valid_position += 1
        clicked_now = []
        for _, group in built:
            clicked = _clicks(group)
            clicked_now.extend(clicked)
            if experiment_features is not None:
                experiment_features.observe(timestamp, group["article_ids"], clicked)
            for item in group["article_ids"]:
                if item not in seen and item in row_by_id:
                    document_frequency[matrix[row_by_id[item]].indices] += 1
                    document_count += 1
                seen.add(item)
        for article_id in clicked_now:
            recent[article_id] += 1
            click_window.append((timestamp, article_id))
        cursor = end
    retrieval = {
        "method": "75 recent-popularity + 25 TF-IDF similarity, 1,000 evenly spaced validation impressions max",
        "sampled_impressions": retrieval_total,
        "clicked_item_recall_at_100": retrieval_hit / retrieval_eligible if retrieval_eligible else None,
        "eligible_clicked_items": retrieval_eligible,
        "clicked_items": retrieval_clicks,
        "eligible_fraction": retrieval_eligible / retrieval_clicks if retrieval_clicks else None,
        "availability_proxy": "article appeared in a strictly earlier impression",
    }
    return groups_by_split, retrieval, text_vectorizer


def _rows(groups):
    x = np.concatenate([group["features"] for group in groups])
    y = np.concatenate([group["labels"] for group in groups])
    sizes = np.asarray([len(group["labels"]) for group in groups], dtype=np.int32)
    return x, y, sizes


def _write_ranking_rows(groups, path: Path) -> None:
    schema = pa.schema([
        ("impression_id", pa.string()), ("user_id", pa.string()), ("timestamp", pa.string()),
        ("article_id", pa.string()), ("label", pa.int8()),
        ("recent_popularity", pa.float32()), ("content_similarity", pa.float32()), ("category_interest", pa.float32()),
    ])
    with pq.ParquetWriter(path, schema) as writer:
        for start in range(0, len(groups), 1000):
            batch = groups[start:start + 1000]
            columns = {name: [] for name in schema.names}
            for group in batch:
                for index, article_id in enumerate(group["article_ids"]):
                    columns["impression_id"].append(group["impression_id"])
                    columns["user_id"].append(group["user_id"])
                    columns["timestamp"].append(group["timestamp"])
                    columns["article_id"].append(article_id)
                    columns["label"].append(group["labels"][index])
                    for feature_index, feature_name in enumerate(FEATURE_NAMES):
                        columns[feature_name].append(group["features"][index][feature_index])
            writer.write_table(pa.Table.from_pydict(columns, schema=schema))


def _score(groups, model, feature_index: int | None = None, cold: bool = False):
    def scorer(group):
        features = group["features"].copy()
        if cold:
            features[:, 1:] = 0
        if model is None:
            return features[:, feature_index]
        return model.predict(features)
    return evaluate(groups, scorer)


def _digest(paths: list[Path], relative_to: Path = DATA) -> dict:
    result = {}
    for path in paths:
        sha = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                sha.update(chunk)
        try:
            name = path.resolve().relative_to(relative_to.resolve()).as_posix()
        except ValueError:
            name = path.as_posix()
        result[name] = {"sha256": sha.hexdigest(), "size_bytes": path.stat().st_size}
    return result


def _git_provenance() -> dict:
    try:
        commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], check=True,
                                capture_output=True, text=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], check=True,
                                    capture_output=True, text=True).stdout.strip())
        return {"commit": commit, "working_tree_clean": not dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "working_tree_clean": None}


def run(accepted_research_terms: bool = False) -> dict:
    """Run the complete model comparison after the user accepts MIND's terms."""
    from .model_comparison import run as run_comparison
    return run_comparison(accepted_research_terms=accepted_research_terms)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Run NewsRank's chronological MIND-small model comparison.")
    parser.add_argument("--validate-only", action="store_true", help="Validate and export prepared TSV tables without fitting models.")
    parser.add_argument("--i-accepted-microsoft-research-terms", action="store_true",
                        help="Confirm you read and accepted Microsoft's research license terms yourself.")
    args = parser.parse_args()
    if not args.i_accepted_microsoft_research_terms:
        parser.error("Read and accept the Microsoft Research License terms yourself before processing MIND data.")
    if args.validate_only:
        train_news, all_news, train, validation = ingest()
        print(json.dumps({"train_articles": len(train_news), "all_articles": len(all_news),
                          "train_impressions": len(train), "validation_impressions": len(validation)}, indent=2))
        return
    print(json.dumps(run(accepted_research_terms=True), indent=2))


if __name__ == "__main__":
    main()
