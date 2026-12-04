"""Bounded M2 feature study on the MIND-small train archive only.

This is exploratory model development, not a confirmatory test or serving export.
"""
from __future__ import annotations

import argparse
import csv
import importlib.metadata
import json
import platform
import uuid
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

import numpy as np

from .experiment_features import FEATURE_GROUP_NAMES, MINILM_MODEL, MINILM_REVISION
from .features import FEATURE_NAMES

HISTORY = FEATURE_GROUP_NAMES["history_features"]
POPULARITY = FEATURE_GROUP_NAMES["popularity_features"]
SEMANTIC = FEATURE_GROUP_NAMES["semantic_features"]
ALL_FEATURES = FEATURE_NAMES + HISTORY + POPULARITY + SEMANTIC
ROUNDS = 120  # Fixed from the previous development study; no new holdout tuning.
VARIANTS = {
    "original": FEATURE_NAMES,
    "plus_popularity": FEATURE_NAMES + POPULARITY,
    "combined": ALL_FEATURES,
    "without_expanded_history": tuple(name for name in ALL_FEATURES if name not in HISTORY),
    "without_semantic": tuple(name for name in ALL_FEATURES if name not in SEMANTIC),
    "without_popularity": tuple(name for name in ALL_FEATURES
                                if name not in ("recent_popularity", *POPULARITY)),
    "popularity_only": ("recent_popularity", *POPULARITY),
}


def feature_matrix(groups, names=ALL_FEATURES):
    """Select explicit columns in declared order, including removal of base features."""
    names = tuple(names)
    if not names or len(set(names)) != len(names) or not set(names) <= set(ALL_FEATURES):
        raise ValueError("Expected a non-empty, unique subset of declared features")
    if not groups:
        raise ValueError("Expected at least one impression")
    blocks = {"features": FEATURE_NAMES, **FEATURE_GROUP_NAMES}
    arrays = {}
    for key, available in blocks.items():
        if not any(name in available for name in names):
            continue
        matrices = []
        for group in groups:
            block = np.asarray(group[key], dtype=np.float32)
            if block.shape != (len(group["labels"]), len(available)):
                raise ValueError(f"Invalid feature block shape: {key}")
            matrices.append(block)
        values = np.concatenate(matrices, axis=0)
        for name in names:
            if name in available:
                arrays[name] = values[:, available.index(name)]
    result = np.column_stack([arrays[name] for name in names])
    if not np.isfinite(result).all():
        raise ValueError("Non-finite feature values")
    return result


def run(accepted_research_terms=False, *, device="cpu"):
    if not accepted_research_terms:
        raise ValueError("Read and accept Microsoft's research license terms yourself before processing MIND data.")

    from . import pipeline
    from . import model_comparison as base
    from .expanded_comparison import _measure, _paired_interval, _slice_summary
    from .experiment_features import ExperimentFeatures

    provenance = pipeline._git_provenance()
    if not provenance.get("commit") or provenance.get("working_tree_clean") is not True:
        raise RuntimeError("Commit the experiment code and run from a clean working tree; preserve unrelated local changes.")

    root = pipeline.DATA / "raw" / "train"
    input_paths = [root / "news.tsv", root / "behaviors.tsv"]
    data_hashes = pipeline._digest(input_paths, relative_to=pipeline.DATA)
    news, train = pipeline.read_split(root)
    known = set(news["id"])
    missing = sum(item not in known for candidates in train["parsed_impressions"] for item, _ in candidates)
    if missing:
        raise ValueError(f"{missing} training candidates lack training-archive metadata")
    times = sorted(train["timestamp"].unique())
    if len(times) < 3:
        raise ValueError("At least three distinct training timestamps are required")
    boundary = times[min(len(times) - 1, max(1, int(len(times) * 0.8)))]

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    run_dir = pipeline.DATA / "results" / "feature_ablation" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    progress = {"run_id": run_id, "status": "running", "stage": "feature replay", "completed_models": []}
    base._save_json(run_dir / "progress.json", progress)
    try:
        state = ExperimentFeatures(news, pipeline.DATA / "processed" / "embeddings", device)
        # Replay the train archive exactly once. Empty second partition avoids reading
        # the inspected official dev archive or running the retrieval benchmark.
        groups, _, _ = pipeline.build_groups(train, train.iloc[0:0], news, experiment_features=state)
        all_groups = groups["train"]
        import pandas as pd

        fit = [g for g in all_groups if pd.Timestamp(g["timestamp"]) < boundary]
        validation = [g for g in all_groups if pd.Timestamp(g["timestamp"]) >= boundary]
        if not fit or not validation:
            raise ValueError("Empty chronological fit or validation partition")
        x_fit = feature_matrix(fit)
        x_validation = feature_matrix(validation)
        y_fit = np.concatenate([g["labels"] for g in fit])
        fit_sizes = np.asarray([len(g["labels"]) for g in fit], dtype=np.int32)
        histories = np.asarray([len(g["history"]) for g in validation])
        validation_times = np.asarray([g["timestamp"] for g in validation])
        distinct = np.unique(validation_times)
        midpoint = distinct[len(distinct) // 2]

        report = {
            "run_id": run_id,
            "evidence_type": "exploratory chronological development validation; official dev not read",
            "dataset": "MIND-small train archive",
            "validation_boundary": pd.Timestamp(boundary).isoformat(),
            "validation_midpoint": str(midpoint),
            "fit_impressions": len(fit),
            "validation_impressions": len(validation),
            "data_hashes": data_hashes,
            "provenance": provenance,
            "software_versions": {
                "python": platform.python_version(),
                **{name: importlib.metadata.version(name) for name in
                   ("numpy", "pandas", "scikit-learn", "lightgbm", "sentence-transformers", "torch")},
            },
            "embedding_encoder": {"model": MINILM_MODEL, "revision": MINILM_REVISION, "device": device},
            "fixed_boosting_rounds": ROUNDS,
            "seed": base.SEED,
            "feature_order": list(ALL_FEATURES),
            "limitations": [
                "The development validation partition has already been inspected.",
                "Models are fitted only on the earlier training partition; no full-train refit or serving export.",
                "Missing history article metadata is not filled from the dev archive.",
                "No claim of causal engagement benefit, live-domain parity or confirmatory model selection.",
            ],
            "models": {},
        }
        # Use the same heuristic and popularity scoring functions as the previous benchmark.
        per_impression = {}
        for name in ("hybrid_heuristic", "recent_popularity"):
            scores = np.concatenate([base._baseline_scorer(name)(g) for g in validation])
            metrics, values = _measure(validation, scores)
            per_impression[name] = values
            report["models"][name] = {"metrics": metrics, "feature_names": list(
                FEATURE_NAMES if name == "hybrid_heuristic" else ("recent_popularity",)
            )}
        for name, names in VARIANTS.items():
            progress.update(stage="fitting validation variants", current_model=name)
            base._save_json(run_dir / "progress.json", progress)
            columns = [ALL_FEATURES.index(feature) for feature in names]
            model = base._new_model("lightgbm_lambdarank", ROUNDS)
            started = perf_counter()
            model.fit(x_fit[:, columns], y_fit, group=fit_sizes, feature_name=list(names))
            fit_seconds = perf_counter() - started
            started = perf_counter()
            scores = model.predict(x_validation[:, columns])
            predict_seconds = perf_counter() - started
            metrics, values = _measure(validation, scores)
            per_impression[name] = values
            report["models"][name] = {
                "metrics": metrics,
                "feature_names": list(names),
                "fit_seconds": round(fit_seconds, 3),
                "validation_batch_predict_seconds": round(predict_seconds, 3),
            }
            progress["completed_models"].append(name)
            base._save_json(run_dir / "progress.json", progress)
            base._save_json(run_dir / "report.json", report)

        for name, details in report["models"].items():
            values = per_impression[name]
            details["validation_windows"] = {
                "earlier": _slice_summary(values, validation_times < midpoint),
                "later": _slice_summary(values, validation_times >= midpoint),
            }
            details["history_cohorts"] = {
                "none": _slice_summary(values, histories == 0),
                "short": _slice_summary(values, (histories >= 1) & (histories <= 3)),
                "established": _slice_summary(values, histories >= 4),
            }
            details["vs_heuristic"] = _paired_interval(
                validation, values, per_impression["hybrid_heuristic"])
            details["vs_popularity_only"] = _paired_interval(
                validation, values, per_impression["popularity_only"])
            details["vs_combined"] = _paired_interval(
                validation, values, per_impression["combined"])

        # Fail visibly if input files or tracked code changed during the experiment.
        if pipeline._git_provenance() != provenance or pipeline._digest(
                input_paths, relative_to=pipeline.DATA) != data_hashes:
            raise RuntimeError("Code or data provenance changed during the run")
        base._save_json(run_dir / "report.json", report)
        with (run_dir / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=[
                "model", "feature_count", "auc", "mrr", "ndcg_at_5", "ndcg_at_10",
            ])
            writer.writeheader()
            for name, details in report["models"].items():
                writer.writerow({
                    "model": name, "feature_count": len(details["feature_names"]),
                    **{key: details["metrics"][key] for key in ("auc", "mrr", "ndcg_at_5", "ndcg_at_10")},
                })
        progress.update(status="completed", stage="complete", current_model=None)
        base._save_json(run_dir / "progress.json", progress)
        return {"run_id": run_id, "output_dir": str(run_dir), "status": "completed"}
    except (Exception, KeyboardInterrupt) as exc:
        progress.update(status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                        error=str(exc) or type(exc).__name__)
        base._save_json(run_dir / "progress.json", progress)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--i-accepted-microsoft-research-terms", action="store_true")
    args = parser.parse_args()
    if not args.i_accepted_microsoft_research_terms:
        parser.error("Read and accept Microsoft's research license terms before running MIND experiments.")
    if args.device == "cuda":
        import torch

        if not torch.cuda.is_available():
            parser.error("CUDA unavailable")
    print(json.dumps(run(accepted_research_terms=True, device=args.device), indent=2))


if __name__ == "__main__":
    main()
