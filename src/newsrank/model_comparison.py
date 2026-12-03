"""Train and compare compact MIND-small ranking baselines and rankers."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRanker
from sklearn.linear_model import LogisticRegression

from . import pipeline
from .features import FEATURE_CONTRACT, FEATURE_CONTRACT_VERSION, FEATURE_NAMES, rank_score
from .metrics import evaluate

DATA = pipeline.DATA
ROOT = pipeline.ROOT
TREE_ROUNDS = (60, 120)
SEED = 17
TRAINED_MODELS = (
    "logistic_regression",
    "lightgbm_classifier",
    "lightgbm_lambdarank",
    "lightgbm_rank_xendcg",
    "xgboost_lambdamart",
)
MODEL_LABELS = {
    "random_order": "Random order",
    "recent_popularity": "Most Popular",
    "tfidf_similarity": "TF-IDF similarity",
    "hybrid_heuristic": "Hybrid heuristic",
    "logistic_regression": "Logistic Regression",
    "lightgbm_classifier": "LightGBM Classifier",
    "lightgbm_lambdarank": "LightGBM LambdaRank",
    "lightgbm_rank_xendcg": "LightGBM RankXENDCG",
    "xgboost_lambdamart": "XGBoost LambdaMART",
}


def _say(message: str) -> None:
    print(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {message}", flush=True)


def _random_scores(group) -> np.ndarray:
    impression_id = group["impression_id"]
    return np.asarray([
        int.from_bytes(hashlib.sha256(f"{SEED}:{impression_id}:{article_id}".encode()).digest()[:8], "big") / 2**64
        for article_id in group["article_ids"]
    ])


def _baseline_scorer(name: str):
    if name == "random_order":
        return _random_scores
    if name == "recent_popularity":
        return lambda group: group["features"][:, 0]
    if name == "tfidf_similarity":
        return lambda group: group["features"][:, 1]
    if name == "hybrid_heuristic":
        return lambda group: np.asarray([rank_score(row.tolist()) for row in group["features"]])
    raise KeyError(name)


def _new_model(name: str, rounds: int | None = None):
    common = {"n_estimators": rounds or 120, "learning_rate": 0.05, "random_state": SEED, "n_jobs": -1}
    if name == "logistic_regression":
        return LogisticRegression(solver="lbfgs", max_iter=250, random_state=SEED)
    if name == "lightgbm_classifier":
        return LGBMClassifier(num_leaves=15, verbosity=-1, **common)
    if name == "lightgbm_lambdarank":
        return LGBMRanker(objective="lambdarank", metric="ndcg", num_leaves=15, verbosity=-1, **common)
    if name == "lightgbm_rank_xendcg":
        return LGBMRanker(objective="rank_xendcg", metric="ndcg", num_leaves=15, verbosity=-1, **common)
    if name == "xgboost_lambdamart":
        from xgboost import XGBRanker
        return XGBRanker(
            objective="rank:ndcg", eval_metric="ndcg@10", tree_method="hist", max_depth=4,
            lambdarank_pair_method="topk", **common,
        )
    raise KeyError(name)


def _fit(name: str, groups, rounds: int | None = None):
    x, y, sizes = pipeline._rows(groups)
    model = _new_model(name, rounds)
    if name in {"lightgbm_lambdarank", "lightgbm_rank_xendcg"}:
        model.fit(x, y, group=sizes)
    elif name == "xgboost_lambdamart":
        model.fit(x, y, group=sizes)
    else:
        model.fit(x, y)
    return model


def _model_scores(model, name: str, group) -> np.ndarray:
    features = group["features"]
    if name in {"logistic_regression", "lightgbm_classifier"}:
        return model.predict_proba(features)[:, 1]
    return model.predict(features)


def _evaluate_model(model, name, groups):
    if not groups:
        return evaluate(groups, None)
    matrix = np.concatenate([group["features"] for group in groups])
    predictions = _model_scores(model, name, {"features": matrix})
    boundaries = np.cumsum([len(group["labels"]) for group in groups[:-1]])
    scores = iter(np.split(predictions, boundaries))
    return evaluate(groups, lambda _: next(scores))


def _save_model(model, name: str, folder: Path) -> Path:
    if name == "logistic_regression":
        path = folder / f"{name}.joblib"
        joblib.dump(model, path)
        return path
    if name == "xgboost_lambdamart":
        path = folder / f"{name}.json"
        model.save_model(path)
        return path
    path = folder / f"{name}.txt"
    model.booster_.save_model(str(path))
    return path


def _score_baselines(groups) -> dict:
    return {name: evaluate(groups, _baseline_scorer(name)) for name in MODEL_LABELS if name not in TRAINED_MODELS}


def _save_json(path: Path, value) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def _csv_rows(split_results: dict, labels=MODEL_LABELS) -> list[dict]:
    rows = []
    for split, result in split_results.items():
        popularity = result["models"]["recent_popularity"]
        for name, metrics in result["models"].items():
            rows.append({
                "split": split,
                "model": name,
                "label": labels[name],
                **metrics,
                "delta_ndcg_at_10_vs_popularity": (
                    metrics["ndcg_at_10"] - popularity["ndcg_at_10"]
                    if metrics["ndcg_at_10"] is not None and popularity["ndcg_at_10"] is not None else None
                ),
                "delta_ndcg_at_10_vs_hybrid_heuristic": (
                    metrics["ndcg_at_10"] - result["models"]["hybrid_heuristic"]["ndcg_at_10"]
                    if metrics["ndcg_at_10"] is not None and result["models"]["hybrid_heuristic"]["ndcg_at_10"] is not None else None
                ),
            })
    return rows


def _save_split_outputs(run_dir: Path, split_results: dict, labels=MODEL_LABELS) -> None:
    for split, content in split_results.items():
        _save_json(run_dir / f"{split}_metrics.json", {"split": split, **content})
    path = run_dir / "comparison.csv.tmp"
    pd.DataFrame(_csv_rows(split_results, labels)).to_csv(path, index=False)
    path.replace(run_dir / "comparison.csv")


def _fit_rounds(name: str, train_groups: list, tune_groups: list) -> tuple[object, int, float, float]:
    best_model = None
    best_rounds = TREE_ROUNDS[0]
    best_score = -1.0
    elapsed = 0.0
    for rounds in TREE_ROUNDS:
        _say(f"Tuning {MODEL_LABELS[name]}: {rounds} boosting rounds")
        start = time.perf_counter()
        candidate = _fit(name, train_groups, rounds)
        elapsed += time.perf_counter() - start
        score = _evaluate_model(candidate, name, tune_groups)["ndcg_at_10"]
        score = score if score is not None else -1.0
        if best_model is None or score > best_score:
            best_model, best_rounds, best_score = candidate, rounds, score
    return best_model, best_rounds, best_score, elapsed


def run(accepted_research_terms: bool = False, *, expanded_device: str | None = None) -> dict:
    """Run the compact comparison and persist progress and split reports locally."""
    if not accepted_research_terms:
        raise ValueError("Read and accept Microsoft's research license terms yourself before processing MIND data.")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    run_dir = DATA / "results" / "model_comparison" / run_id
    model_dir = run_dir / "models"
    model_dir.mkdir(parents=True, exist_ok=False)
    progress = {"run_id": run_id, "status": "running", "stage": "reading data", "current_model": None,
                "completed_models": [], "output_dir": str(run_dir)}
    _save_json(run_dir / "progress.json", progress)
    try:
        return _run_comparison(run_id, run_dir, model_dir, progress, expanded_device)
    except (Exception, KeyboardInterrupt) as exc:
        progress.update(status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                        error=str(exc) or type(exc).__name__)
        _save_json(run_dir / "progress.json", progress)
        raise


def _run_comparison(run_id, run_dir, model_dir, progress, expanded_device):
    _say("Reading prepared MIND-small train and dev files")
    train_news, all_news, train, official_dev = pipeline.ingest()
    if train.empty or official_dev.empty:
        raise ValueError("MIND-small train and dev behavior tables must both be non-empty")
    if train["timestamp"].max() >= official_dev["timestamp"].min():
        raise ValueError("MIND-small train timestamps must end before dev timestamps begin")

    times = sorted(train["timestamp"].unique())
    if len(times) < 2:
        raise ValueError("At least two distinct MIND-small train timestamps are required for a tune split")
    split_index = min(len(times) - 1, max(1, int(len(times) * 0.8)))
    boundary = times[split_index]
    _say("Building point-in-time features once for all models")
    progress["stage"] = "building point-in-time features"
    _save_json(run_dir / "progress.json", progress)
    extra_features = None
    if expanded_device is not None:
        from .experiment_features import ExperimentFeatures
        extra_features = ExperimentFeatures(all_news, DATA / "processed" / "embeddings", expanded_device)
    groups, retrieval, _ = pipeline.build_groups(train, official_dev, all_news, experiment_features=extra_features)
    fit_groups = [group for group in groups["train"] if pd.Timestamp(group["timestamp"]) < boundary]
    tune_groups = [group for group in groups["train"] if pd.Timestamp(group["timestamp"]) >= boundary]
    all_train_groups = groups["train"]
    test_groups = groups["validation"]
    if not fit_groups or not tune_groups or not test_groups:
        raise ValueError("Chronological train/validation/test split produced an empty partition")

    processed = DATA / "processed" / "v1"
    pipeline._write_ranking_rows(fit_groups, processed / "ranking_train.parquet")
    pipeline._write_ranking_rows(tune_groups, processed / "ranking_validation.parquet")
    pipeline._write_ranking_rows(test_groups, processed / "ranking_test.parquet")
    _save_json(processed / "splits.json", {
        "fit_impressions": len(fit_groups), "validation_impressions": len(tune_groups),
        "test_impressions": len(test_groups), "test_source": "MINDsmall_dev",
        "train_tune_boundary": pd.Timestamp(boundary).isoformat(),
        "all_candidates_grouped_by_impression": True,
    })

    split_results = {
        "train": {"role": "earliest 80% of MIND-small train archive; in-sample diagnostics",
                  "source": "MINDsmall_train", "models": _score_baselines(fit_groups)},
        "validation": {"role": "latest 20% of MIND-small train archive; used for model selection",
                       "source": "MINDsmall_train", "models": _score_baselines(tune_groups)},
        "test": {"role": "final holdout; original source is MIND-small dev",
                 "source": "MINDsmall_dev", "models": _score_baselines(test_groups)},
    }
    _save_split_outputs(run_dir, split_results)
    progress["completed_models"] = list(split_results["train"]["models"])

    model_info = {
        "random_order": {"label": MODEL_LABELS["random_order"], "role": "seeded sanity check"},
        "recent_popularity": {"label": MODEL_LABELS["recent_popularity"], "role": "past-only 24-hour popularity baseline"},
        "tfidf_similarity": {"label": MODEL_LABELS["tfidf_similarity"], "role": "title similarity baseline"},
        "hybrid_heuristic": {"label": MODEL_LABELS["hybrid_heuristic"], "role": "fixed deterministic heuristic"},
    }
    tuned_models = {}
    final_models = {}
    progress.update({"stage": "training models", "fit_impressions": len(fit_groups),
                     "validation_impressions": len(tune_groups), "test_impressions": len(test_groups)})
    _save_json(run_dir / "progress.json", progress)

    for name in TRAINED_MODELS:
        progress["current_model"] = name
        _save_json(run_dir / "progress.json", progress)
        if name == "logistic_regression":
            _say("Fitting Logistic Regression")
            start = time.perf_counter()
            tuned_model = _fit(name, fit_groups)
            validation_seconds = time.perf_counter() - start
            selected_rounds = None
            validation_score = _evaluate_model(tuned_model, name, tune_groups)["ndcg_at_10"]
        else:
            tuned_model, selected_rounds, validation_score, validation_seconds = _fit_rounds(name, fit_groups, tune_groups)
        tuned_models[name] = tuned_model

        _say(f"Refitting {MODEL_LABELS[name]} on the full MIND-small train archive")
        start = time.perf_counter()
        final_model = _fit(name, all_train_groups, selected_rounds)
        final_seconds = time.perf_counter() - start
        final_models[name] = final_model
        model_path = _save_model(final_model, name, model_dir)
        model_info[name] = {
            "label": MODEL_LABELS[name],
            "role": "learned model",
            "selected_boosting_rounds": selected_rounds,
            "selection_metric": "validation nDCG@10" if selected_rounds is not None else "fixed logistic baseline",
            "validation_ndcg_at_10": validation_score,
            "validation_fit_seconds": round(validation_seconds, 3),
            "final_fit_seconds": round(final_seconds, 3),
            "artifact": model_path.relative_to(run_dir).as_posix(),
        }
        split_results["train"]["models"][name] = _evaluate_model(tuned_model, name, fit_groups)
        split_results["validation"]["models"][name] = _evaluate_model(tuned_model, name, tune_groups)
        split_results["test"]["models"][name] = _evaluate_model(final_model, name, test_groups)
        progress["completed_models"].append(name)
        progress["current_model"] = None
        _save_split_outputs(run_dir, split_results)
        _save_json(run_dir / "progress.json", progress)
        _say(f"Saved {MODEL_LABELS[name]} train/validation/test metrics")

    report = {
        "run_id": run_id,
        "dataset": "MIND-small",
        "evidence_type": "offline chronological impression replay; not an online user study",
        "test_source": "MINDsmall_dev; the archive is officially named dev and is used once here as a final holdout",
        "split_boundaries": {
            "train_start": train["timestamp"].min().isoformat(),
            "train_tune_boundary": pd.Timestamp(boundary).isoformat(),
            "train_end": train["timestamp"].max().isoformat(),
            "test_start": official_dev["timestamp"].min().isoformat(),
            "test_end": official_dev["timestamp"].max().isoformat(),
            "fit_impressions": len(fit_groups),
            "validation_impressions": len(tune_groups),
            "test_impressions": len(test_groups),
            "all_candidates_grouped_by_impression": True,
            "timestamp_ties_kept_together": True,
        },
        "features": list(FEATURE_NAMES),
        "feature_contract": FEATURE_CONTRACT,
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "model_labels": MODEL_LABELS,
        "model_details": model_info,
        "tree_rounds_tested": list(TREE_ROUNDS),
        "seed": SEED,
        "split_metrics": split_results,
        "retrieval": retrieval,
        "limitations": [
            "Ranking metrics are conditional on articles shown in logged impressions.",
            "Clicks are implicit feedback; offline ranking does not establish causal online benefit.",
            "The official MIND-small dev archive is the final holdout for this run; selecting a winner from its scores makes the comparison exploratory.",
            "These title-only MIND results do not qualify a learned model for live publisher headlines.",
        ],
    }
    raw_paths = [DATA / "raw" / split / name for split in ("train", "validation") for name in ("news.tsv", "behaviors.tsv")]
    report["data_hashes"] = pipeline._digest(raw_paths)
    report["provenance"] = pipeline._git_provenance()
    report["software_versions"] = {"python": platform.python_version()}
    for package in ("pandas", "numpy", "pyarrow", "scikit-learn", "lightgbm"):
        report["software_versions"][package] = importlib.metadata.version(package)
    report["software_versions"]["xgboost"] = importlib.metadata.version("xgboost-cpu")
    report["data_counts"] = {"train_news": len(train_news), "all_news": len(all_news),
                              "train_behaviors": len(train), "dev_behaviors": len(official_dev)}

    lambda_ranker = final_models["lightgbm_lambdarank"]
    short_history = [group for group in test_groups if len(group["history"]) <= 3]
    train_articles = {item for group in all_train_groups for item in group["article_ids"]}
    unseen_click_groups = [group for group in test_groups if any(
        label and article_id not in train_articles
        for article_id, label in zip(group["article_ids"], group["labels"]))]

    zero_history_groups = [
        {**group, "features": group["features"] * np.asarray([1, 0, 0], dtype=np.float32)}
        for group in test_groups
    ]
    simulations = {
        "zero_history": {
            "label": "simulation: content-similarity and category-interest features cleared",
            "lightgbm_lambdarank": _evaluate_model(lambda_ranker, "lightgbm_lambdarank", zero_history_groups),
        },
        "short_history_at_most_3": {
            "impressions": len(short_history),
            "lightgbm_lambdarank": _evaluate_model(lambda_ranker, "lightgbm_lambdarank", short_history),
        },
        "impressions_with_at_least_one_clicked_item_unseen_in_training": {
            "impressions": len(unseen_click_groups),
            "selection_rule": "impression contains a clicked article absent from training candidates",
            "lightgbm_lambdarank": _evaluate_model(lambda_ranker, "lightgbm_lambdarank", unseen_click_groups),
        },
    }
    report["simulations"] = simulations
    if expanded_device is not None:
        from .expanded_comparison import run_additions
        run_additions(run_dir, progress, report, split_results,
                      fit_groups, tune_groups, all_train_groups, test_groups, all_news,
                      tuned_models, final_models, expanded_device)
        _save_json(run_dir / "report.json", report)
        progress.update(status="completed", stage="complete", completed_models=list(report["model_labels"]))
        _save_json(run_dir / "progress.json", progress)
        _say(f"Finished. All reports and model files are in {run_dir}")
        return {"run_id": run_id, "output_dir": str(run_dir), "models": list(report["model_labels"]),
                "test_impressions": len(test_groups)}
    _save_json(run_dir / "report.json", report)

    selected_ranker = final_models["lightgbm_lambdarank"]
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    ranker_path = artifacts / "ranker.txt"
    selected_ranker.booster_.save_model(str(ranker_path))
    (artifacts / "ranker_features.json").write_text(json.dumps(list(FEATURE_NAMES), indent=2), encoding="utf-8")
    ranker_hash = hashlib.sha256(ranker_path.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 1,
        "artifact_id": ranker_hash,
        "format": "lightgbm_text",
        "model_file": ranker_path.name,
        "sha256": ranker_hash,
        "dataset": "MIND-small",
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "features": list(FEATURE_NAMES),
        "scope": "offline MIND-small replay and local demo only",
        "live_ranker_qualified": False,
        "code_commit": report["provenance"]["commit"],
        "input_sha256": report["data_hashes"],
        "split_boundaries": report["split_boundaries"],
        "comparison_run": run_id,
    }
    _save_json(artifacts / "ranker_manifest.json", manifest)

    test_metrics = split_results["test"]["models"]
    popularity = test_metrics["recent_popularity"]
    evaluation = {
        "dataset": report["dataset"],
        "evidence_type": report["evidence_type"],
        "holdout_impressions": report["split_boundaries"]["test_impressions"],
        "test_source": report["test_source"],
        "models": test_metrics,
        "model_labels": MODEL_LABELS,
        "delta_vs_recent_popularity": {
            name: {key: metrics[key] - popularity[key] if metrics[key] is not None and popularity[key] is not None else None
                   for key in ("auc", "mrr", "ndcg_at_5", "ndcg_at_10")}
            for name, metrics in test_metrics.items() if name != "recent_popularity"
        },
        "delta_vs_hybrid_heuristic": {
            name: {"ndcg_at_10": metrics["ndcg_at_10"] - test_metrics["hybrid_heuristic"]["ndcg_at_10"]
                   if metrics["ndcg_at_10"] is not None and test_metrics["hybrid_heuristic"]["ndcg_at_10"] is not None else None}
            for name, metrics in test_metrics.items() if name != "hybrid_heuristic"
        },
        "comparison_run": (run_dir / "report.json").relative_to(DATA).as_posix(),
        "artifact": {"id": ranker_hash, "format": "lightgbm_text", "manifest": "artifacts/ranker_manifest.json"},
        "retrieval": retrieval,
        "simulations": simulations,
        "limitations": report["limitations"],
    }
    _save_json(DATA / "results" / "evaluation.json", evaluation)
    progress.update({"status": "completed", "stage": "complete", "completed_models": list(MODEL_LABELS)})
    _save_json(run_dir / "progress.json", progress)
    _say(f"Finished. All reports and model files are in {run_dir}")
    return {"run_id": run_id, "output_dir": str(run_dir), "models": list(MODEL_LABELS),
            "test_impressions": len(test_groups)}
