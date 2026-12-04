"""Candidate retrieval comparison on MIND-small training-archive validation only."""
from __future__ import annotations

import argparse
import csv
import importlib.metadata
import json
import platform
import uuid
from datetime import datetime, timezone
from time import perf_counter

import numpy as np

from .experiment_features import MINILM_MODEL, MINILM_REVISION, SEMANTIC_HISTORY_SIZE, _minilm_embeddings
from .features import article_text, batch_candidate_features

BUDGET = 100
LEGACY = "legacy_75_popularity_25_lexical"
MATCHED = "hybrid_75_popularity_25_lexical"
METHODS = ("popularity", "lexical", "semantic", MATCHED,
           "hybrid_50_popularity_25_lexical_25_semantic")
ALL_METHODS = (LEGACY, *METHODS)


def _mix(sources, fallback, k):
    selected = []
    used = set()
    for order, quota in (*sources, (fallback, k)):
        added = 0
        for item in order:
            if len(selected) == k:
                return selected
            if added >= quota:
                break
            if item not in used:
                selected.append(item)
                used.add(item)
                added += 1
    return selected


def rank_candidates(seen, history, popularity, matrix, row_by_id, vectorizer,
                    articles, document_frequency, document_count, embeddings, k=BUDGET):
    """Equal-budget retrieval from strictly earlier observed articles.

    Use popularity when no usable history signal exists. Score ties use article ID.
    """
    if k < 1:
        raise ValueError("Candidate budget must be positive")
    available = sorted(seen)
    if not available:
        return {name: [] for name in METHODS}
    k = min(k, len(available))
    pop = sorted(available, key=lambda item: (-popularity.get(item, 0), item))
    lexical = semantic = pop
    if any(item in row_by_id for item in history):
        features = batch_candidate_features(
            [articles[item] for item in available], history, {}, articles,
            vectorizer, row_by_id, matrix, document_frequency, document_count,
        )
        scores = np.asarray([row[1] for row in features], dtype=float)
        if not np.isfinite(scores).all():
            raise ValueError("Non-finite lexical similarity")
        if np.any(scores != 0):
            lexical = [available[i] for i in np.argsort(-scores, kind="stable")]

    history_rows = [row_by_id[item] for item in history[-SEMANTIC_HISTORY_SIZE:]
                    if item in row_by_id]
    if history_rows:
        profile = embeddings[history_rows].mean(axis=0)
        norm = np.linalg.norm(profile)
        if not np.isfinite(norm):
            raise ValueError("Non-finite semantic profile")
        if norm > 0:
            scores = embeddings[[row_by_id[item] for item in available]] @ (profile / norm)
            if not np.isfinite(scores).all():
                raise ValueError("Non-finite semantic similarity")
            if np.any(scores != 0):
                semantic = [available[i] for i in np.argsort(-scores, kind="stable")]

    first = k * 3 // 4
    half = k // 2
    quarter = k // 4
    return {
        "popularity": pop[:k],
        "lexical": lexical[:k],
        "semantic": semantic[:k],
        MATCHED: _mix(((pop, first), (lexical, k - first)), pop, k),
        "hybrid_50_popularity_25_lexical_25_semantic": _mix(
            ((pop, half), (lexical, quarter), (semantic, k - half - quarter)), pop, k),
    }


def _recalls(records, method):
    return [row["methods"][method]["hits"] / row["eligible"] if row["eligible"] else None
            for row in records]


def _summarize(records, method):
    eligible = sum(row["eligible"] for row in records)
    clicked = sum(row["clicked"] for row in records)
    hits = sum(row["methods"][method]["hits"] for row in records)
    recalls = [value for value in _recalls(records, method) if value is not None]
    return {
        "sampled_impressions": len(records),
        "impressions_with_eligible_clicks": len(recalls),
        "clicked_items": clicked,
        "eligible_clicked_items": eligible,
        "eligible_fraction": eligible / clicked if clicked else None,
        "retrieved_clicked_items": hits,
        "micro_recall_at_100_eligible": hits / eligible if eligible else None,
        "macro_recall_at_100_eligible": float(np.mean(recalls)) if recalls else None,
        "recall_at_100_all_clicked": hits / clicked if clicked else None,
        "mean_candidates_returned": float(np.mean([
            row["methods"][method]["returned"] for row in records
        ])) if records else None,
    }


class RetrievalComparison:
    def __init__(self, embeddings):
        self.embeddings = embeddings
        self.records = []

    def __call__(self, group, seen, popularity, matrix, row_by_id, vectorizer,
                 articles, document_frequency, document_count, legacy):
        started = perf_counter()
        rankings = rank_candidates(seen, group["history"], popularity, matrix, row_by_id,
                                   vectorizer, articles, document_frequency, document_count,
                                   self.embeddings)
        elapsed = perf_counter() - started
        for name, items in rankings.items():
            if (len(items) != min(BUDGET, len(seen)) or len(set(items)) != len(items)
                    or not set(items) <= seen):
                raise ValueError(f"Invalid candidate budget or eligibility for {name}")
        # Use click labels only for evaluation, after retrieval is complete.
        clicked = {item for item, label in zip(group["article_ids"], group["labels"], strict=True)
                   if label == 1}
        eligible = clicked & seen
        rankings[LEGACY] = legacy
        self.records.append({
            "user_id": group["user_id"], "timestamp": group["timestamp"],
            "history_length": len(group["history"]), "pool_size": len(seen),
            "clicked": len(clicked), "eligible": len(eligible),
            "shared_retrieval_seconds": elapsed,
            "methods": {name: {"hits": len(eligible & set(items)), "returned": len(items)}
                        for name, items in rankings.items()},
        })

    def report(self):
        from .expanded_comparison import _paired_interval

        records = self.records
        if not records:
            raise ValueError("No sampled validation impressions")
        methods = {}
        for method in ALL_METHODS:
            summary = _summarize(records, method)
            summary["history_cohorts"] = {
                "none": _summarize([row for row in records if row["history_length"] == 0], method),
                "short": _summarize([row for row in records if 1 <= row["history_length"] <= 3], method),
                "established": _summarize([row for row in records if row["history_length"] >= 4], method),
            }
            summary["paired_macro_recall_delta_vs_budget_matched_hybrid"] = _paired_interval(
                records, _recalls(records, method), _recalls(records, MATCHED))
            methods[method] = summary
        elapsed = [row["shared_retrieval_seconds"] for row in records]
        return {
            "candidate_budget": BUDGET,
            "availability_proxy": "article appeared in a strictly earlier impression",
            "sampled_impressions": len(records),
            "mean_eligible_pool_size": float(np.mean([row["pool_size"] for row in records])),
            "shared_retrieval_seconds_p50": float(np.median(elapsed)),
            "shared_retrieval_seconds_p95": float(np.quantile(elapsed, 0.95)),
            "legacy_reference": LEGACY, "budget_matched_reference": MATCHED,
            "methods": methods,
        }


def run(accepted_research_terms=False, *, device="cpu"):
    if not accepted_research_terms:
        raise ValueError("Read and accept Microsoft's research license terms yourself before processing MIND data.")

    import pandas as pd
    from . import pipeline
    from .model_comparison import _save_json

    provenance = pipeline._git_provenance()
    if not provenance.get("commit") or provenance.get("working_tree_clean") is not True:
        raise RuntimeError("Run from a clean committed checkout; preserve unrelated changes.")

    root = pipeline.DATA / "raw" / "train"
    input_paths = [root / "news.tsv", root / "behaviors.tsv"]
    data_hashes = pipeline._digest(input_paths, relative_to=pipeline.DATA)
    news, train = pipeline.read_split(root)
    known = set(news["id"])
    missing = sum(item not in known for candidates in train["parsed_impressions"] for item, _ in candidates)
    if missing:
        raise ValueError(f"{missing} training candidates lack training-archive metadata")
    times = sorted(train["timestamp"].unique())
    if len(times) < 2:
        raise ValueError("At least two distinct training timestamps are required")
    boundary = times[min(len(times) - 1, max(1, int(len(times) * 0.8)))]
    fit = train[train["timestamp"] < boundary]
    validation = train[train["timestamp"] >= boundary]

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    run_dir = pipeline.DATA / "results" / "retrieval_comparison" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    progress = {"run_id": run_id, "status": "running", "stage": "embeddings"}
    _save_json(run_dir / "progress.json", progress)
    started = perf_counter()
    try:
        rows = news.to_dict("records")
        embeddings = _minilm_embeddings(
            [str(row["id"]) for row in rows], [article_text(row) for row in rows],
            pipeline.DATA / "processed" / "embeddings", device)
        embedding_seconds = perf_counter() - started
        comparison = RetrievalComparison(embeddings)
        progress["stage"] = "chronological retrieval replay"
        _save_json(run_dir / "progress.json", progress)
        groups, original, _ = pipeline.build_groups(fit, validation, news, retrieval_observer=comparison)
        del groups
        report = comparison.report()
        legacy = report["methods"][LEGACY]
        if (legacy["micro_recall_at_100_eligible"] != original["clicked_item_recall_at_100"]
                or legacy["eligible_clicked_items"] != original["eligible_clicked_items"]
                or legacy["clicked_items"] != original["clicked_items"]
                or report["sampled_impressions"] != original["sampled_impressions"]):
            raise RuntimeError("Legacy retrieval diagnostic disagrees with replay")
        report.update(
            run_id=run_id,
            evidence_type="exploratory development validation; official dev archive not read",
            dataset="MIND-small train archive",
            validation_boundary=pd.Timestamp(boundary).isoformat(),
            fit_impressions=len(fit), validation_impressions=len(validation),
            sampling="up to 1000 evenly spaced validation impressions; no label-based sampling",
            data_hashes=data_hashes, provenance=provenance,
            software_versions={"python": platform.python_version(), **{
                name: importlib.metadata.version(name) for name in
                ("numpy", "pandas", "scikit-learn", "sentence-transformers", "torch")}},
            embedding_encoder={"model": MINILM_MODEL, "revision": MINILM_REVISION, "device": device},
            embedding_prepare_seconds=round(embedding_seconds, 3),
            total_elapsed_seconds=round(perf_counter() - started, 3),
            limitations=[
                "The development validation partition has been inspected before.",
                "Logged clicks and prior appearance are proxies, not full-catalog relevance judgments.",
                "The legacy reference may return fewer than 100 candidates; use matched methods for fair comparisons.",
                "Semantic and lexical methods differ in representation and history caps.",
                "Shared retrieval timings exclude embedding preparation, legacy retrieval and replay feature computation.",
                "No inference policy is exported to serving.",
            ],
        )
        if pipeline._git_provenance() != provenance or pipeline._digest(
                input_paths, relative_to=pipeline.DATA) != data_hashes:
            raise RuntimeError("Code or input data changed during the experiment")
        _save_json(run_dir / "report.json", report)
        keys = ["sampled_impressions", "impressions_with_eligible_clicks", "clicked_items",
                "eligible_clicked_items", "eligible_fraction", "retrieved_clicked_items",
                "micro_recall_at_100_eligible", "macro_recall_at_100_eligible",
                "recall_at_100_all_clicked", "mean_candidates_returned"]
        with (run_dir / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=["method", *keys])
            writer.writeheader()
            for name, metrics in report["methods"].items():
                writer.writerow({"method": name, **{key: metrics[key] for key in keys}})
        progress.update(status="completed", stage="complete")
        _save_json(run_dir / "progress.json", progress)
        return {"run_id": run_id, "output_dir": str(run_dir), "status": "completed"}
    except (Exception, KeyboardInterrupt) as exc:
        progress.update(status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                        error=str(exc) or type(exc).__name__)
        _save_json(run_dir / "progress.json", progress)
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
