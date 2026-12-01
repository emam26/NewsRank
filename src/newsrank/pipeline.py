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

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from lightgbm import LGBMRanker
from sklearn.feature_extraction.text import HashingVectorizer

from .features import FEATURE_CONTRACT, FEATURE_CONTRACT_VERSION, FEATURE_NAMES, article_text, batch_candidate_features
from .metrics import evaluate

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


def build_groups(train: pd.DataFrame, validation: pd.DataFrame, all_news: pd.DataFrame):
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
    while cursor < len(events):
        timestamp = events[cursor][0]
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
            groups_by_split[split_name].append(group)
            built.append((split_name, group))
        for split_name, group in built:
            if split_name != "validation":
                continue
            if valid_position in retrieval_sample:
                retrieved = _retrieve(seen, group["history"], recent, matrix, row_by_id, text_vectorizer,
                                      articles, document_frequency, document_count)
                clicked = _clicks(group)
                eligible = clicked & seen
                retrieval_clicks += len(clicked)
                retrieval_eligible += len(eligible)
                retrieval_hit += len(eligible & retrieved)
                retrieval_total += 1
            valid_position += 1
        clicked_now = []
        for _, group in built:
            clicked_now.extend(_clicks(group))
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


def run() -> dict:
    train_news, all_news, train, validation = ingest()
    if train.empty or validation.empty:
        raise ValueError("MIND training and validation behavior tables must both be non-empty")
    if train["timestamp"].max() >= validation["timestamp"].min():
        raise ValueError("MIND training timestamps must end before official validation timestamps begin")
    # Split on distinct timestamps so every impression at a shared time stays together.
    times = sorted(train["timestamp"].unique())
    if len(times) < 2:
        raise ValueError("At least two distinct training timestamps are required for a chronological tune split")
    split_index = min(len(times) - 1, max(1, math.floor(len(times) * 0.8)))
    boundary = times[split_index]
    groups, retrieval, _ = build_groups(train, validation, all_news)
    processed = DATA / "processed" / "v1"
    _write_ranking_rows(groups["train"], processed / "ranking_train.parquet")
    _write_ranking_rows(groups["validation"], processed / "ranking_validation.parquet")
    train_groups = [group for group in groups["train"] if pd.Timestamp(group["timestamp"]) < boundary]
    tune_groups = [group for group in groups["train"] if pd.Timestamp(group["timestamp"]) >= boundary]
    if not train_groups or not tune_groups:
        raise ValueError("Temporal train/tune split produced an empty partition")
    x_train, y_train, train_sizes = _rows(train_groups)
    best_trees = 60
    best_score = -1.0
    for trees in (60, 120):
        candidate = LGBMRanker(objective="lambdarank", metric="ndcg", n_estimators=trees, learning_rate=0.05,
                               num_leaves=15, random_state=17, n_jobs=-1, verbosity=-1)
        candidate.fit(x_train, y_train, group=train_sizes)
        score = _score(tune_groups, candidate)["ndcg_at_10"] or 0.0
        if score > best_score:
            best_trees, best_score = trees, score
    x_full, y_full, full_sizes = _rows(groups["train"])
    final_model = LGBMRanker(objective="lambdarank", metric="ndcg", n_estimators=best_trees, learning_rate=0.05,
                             num_leaves=15, random_state=17, n_jobs=-1, verbosity=-1)
    final_model.fit(x_full, y_full, group=full_sizes)
    holdout = groups["validation"]
    unseen_train_articles = {item for group in groups["train"] for item in group["article_ids"]}
    unseen_groups = [group for group in holdout if any(label and item not in unseen_train_articles for item, label in zip(group["article_ids"], group["labels"]))]
    short_history = [group for group in holdout if len(group["history"]) <= 3]
    known_articles = set(all_news["id"])
    missing_history_metadata = sum(
        item not in known_articles
        for frame in (train, validation)
        for history in frame["history"]
        for item in str(history).split()
    )
    split_info = {
        "training_start": train["timestamp"].min().isoformat(),
        "training_end": train["timestamp"].max().isoformat(),
        "train_tune_boundary": pd.Timestamp(boundary).isoformat(),
        "official_validation_start": validation["timestamp"].min().isoformat(),
        "official_validation_end": validation["timestamp"].max().isoformat(),
        "train_impressions": len(train_groups), "tune_impressions": len(tune_groups),
        "holdout_impressions": len(holdout), "all_candidates_grouped_by_impression": True,
    }
    software_versions = {"python": platform.python_version()}
    for package in ("pandas", "numpy", "pyarrow", "scikit-learn", "lightgbm"):
        software_versions[package] = importlib.metadata.version(package)
    results = {
        "dataset": "MIND-small",
        "evidence_type": "offline impression replay; not an online user study",
        "software_versions": software_versions,
        "split_boundaries": split_info,
        "feature_contract": FEATURE_CONTRACT,
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "feature_config": {"recent_popularity_hours": 24, "text_hash_dimensions": 2**18,
                           "text_idf": "updated from articles in strictly earlier impressions",
                           "timestamp_ties": "score the whole timestamp batch before updating replay state"},
        "features": list(FEATURE_NAMES),
        "training_config": {"objective": "lambdarank", "num_leaves": 15, "learning_rate": 0.05,
                            "selected_trees": best_trees, "seed": 17, "n_jobs": -1},
        "tuning": {"selected_by": "nDCG@10 on later 20% of training impressions", "ndcg_at_10": best_score},
        "holdout_impressions": len(holdout),
        "models": {
            "recent_popularity": _score(holdout, None, feature_index=0),
            "tfidf_similarity": _score(holdout, None, feature_index=1),
            "lightgbm_lambdarank": _score(holdout, final_model),
        },
        "simulations": {
            "zero_history": {"label": "simulation: history and user-interest features cleared", "lightgbm_lambdarank": _score(holdout, final_model, cold=True)},
            "short_history_at_most_3": {"impressions": len(short_history), "lightgbm_lambdarank": _score(short_history, final_model)},
            "impressions_with_at_least_one_clicked_item_unseen_in_training": {
                "impressions": len(unseen_groups),
                "selection_rule": "impression contains a clicked article absent from training candidates",
                "lightgbm_lambdarank": _score(unseen_groups, final_model)},
        },
        "retrieval": retrieval,
        "limitations": ["Ranking metrics are conditional on articles shown in logged impressions.", "MIND clicks are implicit feedback; offline ranking does not establish causal online benefit."],
    }
    baseline = results["models"]["recent_popularity"]
    results["delta_vs_recent_popularity"] = {
        name: {metric: (value[metric] - baseline[metric]) if value[metric] is not None and baseline[metric] is not None else None
               for metric in ("ndcg_at_10", "mrr")}
        for name, value in results["models"].items() if name != "recent_popularity"
    }
    output = DATA / "results"
    output.mkdir(parents=True, exist_ok=True)
    raw_paths = [DATA / "raw" / split / name for split in ("train", "validation") for name in ("news.tsv", "behaviors.tsv")]
    input_hashes = _digest(raw_paths)
    artifact_dir = ROOT / "artifacts"
    artifact_dir.mkdir(exist_ok=True)
    model_path = artifact_dir / "ranker.txt"
    final_model.booster_.save_model(str(model_path))
    (artifact_dir / "ranker_features.json").write_text(json.dumps(list(FEATURE_NAMES), indent=2), encoding="utf-8")
    model_sha256 = hashlib.sha256(model_path.read_bytes()).hexdigest()
    provenance = _git_provenance()
    manifest = {
        "schema_version": 1,
        "artifact_id": model_sha256,
        "format": "lightgbm_text",
        "model_file": model_path.name,
        "sha256": model_sha256,
        "dataset": "MIND-small",
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "features": list(FEATURE_NAMES),
        "scope": "offline MIND-small replay and local demo only",
        "live_ranker_qualified": False,
        "code_commit": provenance["commit"],
        "input_sha256": input_hashes,
        "split_boundaries": split_info,
    }
    (artifact_dir / "ranker_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    results["provenance"] = provenance
    results["data_version"] = {
        "sha256": input_hashes,
        "schema": {"news_columns": NEWS_COLUMNS, "behavior_columns": BEHAVIOR_COLUMNS},
        "train_news": len(train_news), "all_news": len(all_news),
        "history_article_ids_missing_metadata": missing_history_metadata,
    }
    results["artifact"] = {"id": model_sha256, "format": "lightgbm_text", "manifest": "artifacts/ranker_manifest.json"}
    (DATA / "processed" / "v1" / "splits.json").write_text(json.dumps(split_info, indent=2), encoding="utf-8")
    (output / "evaluation.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Build the versioned MIND tables and run temporal ranking evaluation.")
    parser.add_argument("--validate-only", action="store_true", help="Parse, validate, and export Parquet without training.")
    args = parser.parse_args()
    if args.validate_only:
        train_news, all_news, train, validation = ingest()
        print(json.dumps({"train_articles": len(train_news), "all_articles": len(all_news), "train_impressions": len(train), "validation_impressions": len(validation)}, indent=2))
        return
    print(json.dumps(run(), indent=2))


if __name__ == "__main__":
    main()
