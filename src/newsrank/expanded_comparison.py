"""Additional offline models, feature ablations, and paired diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import version
from time import perf_counter

import joblib
import numpy as np
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier

from . import model_comparison as base
from .experiment_features import FEATURE_GROUP_NAMES, MINILM_MODEL, MINILM_REVISION
from .features import FEATURE_NAMES, rank_score
from .metrics import ranking_metrics, summarize_metrics


@dataclass(frozen=True)
class Experiment:
    name: str
    model: str
    label: str
    features: tuple[str, ...] = ()


def experiments():
    yield Experiment("embedding_similarity", "cosine", "MiniLM embedding similarity")
    yield Experiment("embedding_hybrid", "hybrid", "Hybrid with MiniLM similarity")
    learners = ("logistic_regression", "lightgbm_lambdarank")
    history = FEATURE_GROUP_NAMES["history_features"]
    popularity = FEATURE_GROUP_NAMES["popularity_features"]
    semantic = FEATURE_GROUP_NAMES["semantic_features"]
    for learner in learners:
        for suffix, columns in (
            ("semantic", semantic[:1]),
            ("history", history),
            ("popularity", popularity),
            ("recent_semantic", semantic[1:]),
            ("combined", history + popularity + semantic),
        ):
            yield Experiment(f"{learner}_{suffix}", learner, f"{base.MODEL_LABELS[learner]} + {suffix.replace('_', ' ')}", columns)
    for model, label in (
        ("random_forest", "Random Forest"), ("extra_trees", "Extra Trees"),
        ("xgboost_classifier", "XGBoost Classifier"), ("catboost_classifier", "CatBoost Classifier"),
        ("catboost_yetirank", "CatBoost YetiRank"),
    ):
        yield Experiment(model, model, label)


def _matrix(groups, names=()):
    columns = [np.concatenate([group["features"] for group in groups])]
    for key, available in FEATURE_GROUP_NAMES.items():
        indexes = [index for index, name in enumerate(available) if name in names]
        if indexes:
            columns.append(np.concatenate([group[key][:, indexes] for group in groups]))
    return np.concatenate(columns, axis=1) if len(columns) > 1 else columns[0]


def _new_model(name, rounds):
    if name in base.TRAINED_MODELS:
        return base._new_model(name, rounds)
    if name in {"random_forest", "extra_trees"}:
        cls = RandomForestClassifier if name == "random_forest" else ExtraTreesClassifier
        return cls(n_estimators=rounds, max_depth=10, min_samples_leaf=32, n_jobs=4, random_state=base.SEED)
    if name == "xgboost_classifier":
        from xgboost import XGBClassifier
        return XGBClassifier(n_estimators=rounds, max_depth=4, learning_rate=0.05,
                             tree_method="hist", n_jobs=4, random_state=base.SEED)
    from catboost import CatBoostClassifier, CatBoostRanker
    params = dict(iterations=rounds, depth=4, learning_rate=0.05, thread_count=4,
                  random_seed=base.SEED, verbose=False, allow_writing_files=False)
    if name == "catboost_yetirank":
        return CatBoostRanker(loss_function="YetiRank:mode=NDCG;top=10", **params)
    return CatBoostClassifier(**params)


def _fit(model_name, matrix, labels, sizes, rounds):
    model = _new_model(model_name, rounds)
    if model_name == "catboost_yetirank":
        model.fit(matrix, labels, group_id=np.repeat(np.arange(len(sizes)), sizes))
    elif model_name == "lightgbm_lambdarank":
        model.fit(matrix, labels, group=sizes)
    else:
        model.fit(matrix, labels)
    return model


def _predictions(model, matrix):
    if hasattr(model, "predict_proba"):
        return model.predict_proba(matrix)[:, 1]
    return model.predict(matrix)


def _measure(groups, flat_scores):
    sizes = np.fromiter((len(group["labels"]) for group in groups), dtype=int)
    values = [ranking_metrics(group["labels"], scores, group["article_ids"])
              for group, scores in zip(groups, np.split(flat_scores, np.cumsum(sizes)[:-1]), strict=True)]
    return summarize_metrics(values), [row["ndcg_at_10"] for row in values]


def _paired_interval(groups, candidate, baseline):
    delta = np.asarray(candidate, dtype=float) - np.asarray(baseline, dtype=float)
    valid = np.isfinite(delta)
    if not valid.any():
        return None
    users = np.asarray([group["user_id"] for group in groups])[valid]
    _, inverse = np.unique(users, return_inverse=True)
    totals = np.bincount(inverse, weights=delta[valid])
    counts = np.bincount(inverse)
    rng = np.random.default_rng(base.SEED)
    if len(counts) < 2:
        return {"delta": float(delta[valid].mean()), "users": len(counts), "ci95": None}
    samples = []
    for _ in range(1000):
        draw = rng.integers(0, len(counts), len(counts))
        samples.append(totals[draw].sum() / counts[draw].sum())
    return {"delta": float(delta[valid].mean()), "users": len(counts),
            "ci95": np.quantile(samples, [0.025, 0.975]).tolist()}


def _slice_summary(values, selected):
    scores = np.asarray(values, dtype=float)[selected]
    scores = scores[np.isfinite(scores)]
    return {"scored_impressions": len(scores), "ndcg_at_10": float(scores.mean()) if len(scores) else None}


def run_additions(run_dir, progress, report, split_results, fit_groups, tune_groups, full_groups,
                  test_groups, all_news, tuned_models, final_models, device):
    from .nrms import train_and_score

    specs = list(experiments())
    labels = {**base.MODEL_LABELS, **{spec.name: spec.label for spec in specs}, "nrms": "NRMS"}
    report["model_labels"] = labels
    report["expanded_feature_groups"] = FEATURE_GROUP_NAMES
    report["test_source"] = "MINDsmall_dev, previously reviewed exploratory holdout"
    report["expanded_device"] = device
    report["embedding_encoder"] = {"model": MINILM_MODEL, "revision": MINILM_REVISION, "text": "headline"}
    for package in ("catboost", "torch", "sentence-transformers"):
        report["software_versions"][package] = version(package)

    splits = {"train": fit_groups, "validation": tune_groups, "test": test_groups}
    training = {}
    for key, groups in (("fit", fit_groups), ("full", full_groups)):
        sizes = np.asarray([len(group["labels"]) for group in groups], dtype=int)
        training[key] = (np.concatenate([group["labels"] for group in groups]), sizes)
    tune_times = np.asarray([group["timestamp"] for group in tune_groups])
    distinct_times = np.unique(tune_times)
    midpoint = distinct_times[len(distinct_times) // 2]
    histories = np.asarray([len(group["history"]) for group in test_groups])
    baseline_values = {}
    all_diagnostics = report["expanded_diagnostics"] = {}
    base_matrices = {split: _matrix(groups) for split, groups in splits.items() if split != "train"}
    for name in base.MODEL_LABELS:
        baseline_values[name] = {}
        for split, models in (("validation", tuned_models), ("test", final_models)):
            groups = splits[split]
            if name in models:
                scores = _predictions(models[name], base_matrices[split])
            else:
                scores = np.concatenate(list(map(base._baseline_scorer(name), groups)))
            _, baseline_values[name][split] = _measure(groups, scores)

    def diagnostics(name, values):
        test = values["test"]
        validation = values["validation"]
        all_diagnostics[name] = {
            "validation_windows": {
                "boundary": str(midpoint),
                "earlier": _slice_summary(validation, tune_times < midpoint),
                "later": _slice_summary(validation, tune_times >= midpoint),
            },
            "test_history": {
                "no_history": _slice_summary(test, histories == 0),
                "short_history_1_to_3": _slice_summary(test, (1 <= histories) & (histories <= 3)),
                "history_4_or_more": _slice_summary(test, histories >= 4),
            },
            "test_vs_hybrid": _paired_interval(test_groups, test, baseline_values["hybrid_heuristic"]["test"]),
        }

    for name, values in baseline_values.items():
        diagnostics(name, values)

    def start(name):
        progress.update(stage="expanded comparison", current_model=name)
        base._save_json(run_dir / "progress.json", progress)
        base._say(f"Running {labels[name]}")

    def save(name, metrics, values, details):
        for split, result in metrics.items():
            split_results[split]["models"][name] = result
        report["model_details"][name] = details
        diagnostics(name, values)
        same_model = next((spec.model for spec in specs if spec.name == name and spec.features), None)
        if same_model is not None:
            all_diagnostics[name]["test_vs_original_model"] = _paired_interval(
                test_groups, values["test"], baseline_values[same_model]["test"],
            )
        progress["completed_models"].append(name)
        progress["current_model"] = None
        base._save_split_outputs(run_dir, split_results, labels)
        base._save_json(run_dir / "report.json", report)
        base._save_json(run_dir / "progress.json", progress)

    for spec in specs:
        start(spec.name)
        started = perf_counter()
        details = {"label": spec.label, "feature_names": [*FEATURE_NAMES, *spec.features]}
        scores = {}
        if spec.model in {"cosine", "hybrid"}:
            details["feature_names"] = ([FEATURE_GROUP_NAMES["semantic_features"][0]] if spec.model == "cosine"
                                        else [FEATURE_NAMES[0], FEATURE_GROUP_NAMES["semantic_features"][0], FEATURE_NAMES[2]])
            for split, groups in splits.items():
                scores[split] = np.concatenate([
                    group["semantic_features"][:, 0] if spec.model == "cosine" else np.asarray([
                        rank_score((pop, similarity, interest))
                        for (pop, _, interest), similarity in zip(group["features"], group["semantic_features"][:, 0], strict=True)
                    ])
                    for group in groups
                ])
        else:
            fit_x = _matrix(fit_groups, spec.features)
            tune_x = _matrix(tune_groups, spec.features)
            candidates = (None,) if spec.model == "logistic_regression" else base.TREE_ROUNDS
            selected = None
            best = -1.0
            for rounds in candidates:
                fitted = _fit(spec.model, fit_x, *training["fit"], rounds)
                prediction = _predictions(fitted, tune_x)
                metric, _ = _measure(tune_groups, prediction)
                value = metric["ndcg_at_10"] if metric["ndcg_at_10"] is not None else -1.0
                if selected is None or value > best:
                    selected, selected_rounds, best = fitted, rounds, value
                    scores["validation"] = prediction
            scores["train"] = _predictions(selected, fit_x)
            del fit_x, tune_x
            full_x = _matrix(full_groups, spec.features)
            final = _fit(spec.model, full_x, *training["full"], selected_rounds)
            del full_x
            scores["test"] = _predictions(final, _matrix(test_groups, spec.features))
            path = run_dir / "models" / f"{spec.name}.joblib"
            joblib.dump(final, path)
            details.update(artifact=path.relative_to(run_dir).as_posix(),
                           artifact_bytes=path.stat().st_size, selected_rounds=selected_rounds)

        measured = {split: _measure(groups, scores[split]) for split, groups in splits.items()}
        details["elapsed_seconds"] = round(perf_counter() - started, 3)
        save(spec.name, {k: v[0] for k, v in measured.items()}, {k: v[1] for k, v in measured.items()}, details)

    start("nrms")
    metrics, details = train_and_score(fit_groups, tune_groups, full_groups, test_groups, all_news, run_dir, device)
    save("nrms", metrics, details.pop("impression_ndcg"), details)
