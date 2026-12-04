"""Read explicitly selected local research reports and return aggregate evidence only."""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data" / "results"
RUNS = {
    "original": ("model_comparison", "20261203T055504Z_af04e9d2", 9),
    "expanded": ("model_comparison", "20261203T105455Z_c343c605", 27),
    "ablation": ("feature_ablation", "20261204T104210Z_056056fd", 9),
    "retrieval": ("retrieval_comparison", "20261204T111621Z_1f21ce94", 6),
}
ID = re.compile(r"^\d{8}T\d{6}Z_[0-9a-f]{8}$")
NAME = re.compile(r"^[a-z0-9_]{1,80}$")
METRICS = ("auc", "mrr", "ndcg_at_5", "ndcg_at_10")
RETRIEVAL = ("sampled_impressions", "eligible_clicked_items", "clicked_items", "eligible_fraction",
             "micro_recall_at_100_eligible", "macro_recall_at_100_eligible",
             "recall_at_100_all_clicked", "mean_candidates_returned")


def _number(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Invalid metric")
    return value


def _fields(values, keys):
    if not isinstance(values, dict) or not all(key in values for key in keys):
        raise ValueError("Missing metrics")
    return {key: _number(values[key]) for key in keys}


def _interval(value):
    if value is None:
        return None
    interval = value.get("ci95")
    if interval is not None and (not isinstance(interval, list) or len(interval) != 2):
        raise ValueError("Invalid interval")
    return {"delta": _number(value.get("delta")), "ci95": [_number(x) for x in interval] if interval else None}


def _read(name, folder, default_id, count):
    run_id = os.getenv(f"NEWSRANK_{name.upper()}_RUN_ID", default_id)
    if not ID.fullmatch(run_id):
        raise ValueError("Invalid configured run ID")
    path = ROOT / folder / run_id
    if not path.exists():
        return {"status": "missing"}
    for file in (path / "progress.json", path / "report.json"):
        if file.stat().st_size > 2_000_000:
            raise ValueError("Report too large")
    progress = json.loads((path / "progress.json").read_text(encoding="utf-8"))
    report = json.loads((path / "report.json").read_text(encoding="utf-8"))
    if progress.get("status") != "completed" or progress.get("run_id") != run_id or report.get("run_id") != run_id:
        raise ValueError("Incomplete or mismatched run")
    models = report.get("methods") if name == "retrieval" else report.get("models") if name == "ablation" else report.get("split_metrics", {}).get("test", {}).get("models")
    if not isinstance(models, dict) or len(models) != count or any(not NAME.fullmatch(key) for key in models):
        raise ValueError("Invalid model set")
    output = {}
    for key, data in models.items():
        if name == "retrieval":
            item = _fields(data, RETRIEVAL)
            item["cohorts"] = {cohort: _fields(value, ("sampled_impressions", "macro_recall_at_100_eligible")) for cohort, value in data.get("history_cohorts", {}).items() if cohort in {"none", "short", "established"}}
            item["interval"] = _interval(data.get("paired_macro_recall_delta_vs_budget_matched_hybrid"))
        else:
            item = _fields(data.get("metrics") if name == "ablation" else data, METRICS)
            if name == "ablation":
                item["cohorts"] = {cohort: _fields(value, ("scored_impressions", "ndcg_at_10")) for cohort, value in data.get("history_cohorts", {}).items() if cohort in {"none", "short", "established"}}
                item["interval"] = _interval(data.get("vs_combined"))
        output[key] = item
    provenance = report.get("provenance", {})
    commit = provenance.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid provenance")
    return {"status": "ready", "run_id": run_id, "commit": commit, "working_tree_clean": provenance.get("working_tree_clean"),
            "scope": "MIND-small dev; exploratory holdout" if name in {"original", "expanded"} else "MIND-small train; exploratory validation",
            "candidate_budget": _number(report.get("candidate_budget")) if name == "retrieval" else None, "models": output}


def research_evidence():
    result = {}
    for name, (folder, run_id, count) in RUNS.items():
        try:
            result[name] = _read(name, folder, run_id, count)
        except (OSError, ValueError, TypeError, AttributeError, json.JSONDecodeError):
            result[name] = {"status": "invalid"}
    return result
