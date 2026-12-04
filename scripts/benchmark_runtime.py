"""Measure the local heuristic, shared features, model checks, and API startup without news-network calls."""
from __future__ import annotations

import argparse
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import numpy as np
from fastapi.testclient import TestClient
from sklearn.feature_extraction.text import HashingVectorizer

ROOT = Path(__file__).resolve().parents[1]


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))
    return round(ordered[index], 3)


def timed(fn, iterations: int) -> dict:
    values = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        values.append((time.perf_counter() - start) * 1000)
    return {"iterations": iterations, "p50_ms": percentile(values, 0.5), "p95_ms": percentile(values, 0.95)}


def peak_rss_mb(pid: int) -> float | None:
    """Read OS-reported peak resident memory for the API child process."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            counters = Counters()
            counters.cb = ctypes.sizeof(counters)
            ok = ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
            return round(counters.PeakWorkingSetSize / (1024 * 1024), 2) if ok else None
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmHWM:"):
                return round(float(line.split()[1]) / 1024, 2)
    except (OSError, ValueError, IndexError):
        pass
    return None


def serving_import_check() -> dict:
    """Check API imports in a fresh process while blocking training-only packages."""
    code = """import builtins, json, sys
blocked = {'torch', 'sentence_transformers', 'catboost', 'xgboost', 'lightgbm', 'pandas', 'pyarrow'}
attempted = set()
original = builtins.__import__
def guard(name, *args, **kwargs):
    root = name.split('.', 1)[0]
    if root in blocked:
        attempted.add(root)
        raise ImportError('optional research dependency blocked for serving check')
    return original(name, *args, **kwargs)
builtins.__import__ = guard
sys.path.insert(0, 'src')
import newsrank.api
print(json.dumps({'loaded': sorted(name for name in blocked if name in sys.modules),
                  'optional_import_attempts': sorted(attempted)}))
"""
    start = time.perf_counter()
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                            text=True, timeout=60, check=False)
    elapsed = round((time.perf_counter() - start) * 1000, 3)
    if result.returncode:
        return {"status": "error", "duration_ms": elapsed, "reason": "fresh API import failed"}
    try:
        imported = json.loads(result.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return {"status": "error", "duration_ms": elapsed, "reason": "fresh API import returned no module report"}
    return {"status": "checked", "duration_ms": elapsed, **imported}


def git_provenance() -> dict:
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                            text=True, timeout=10, check=False)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                            text=True, timeout=10, check=False)
    return {
        "commit": commit.stdout.strip() if commit.returncode == 0 else None,
        "working_tree_clean": status.returncode == 0 and not status.stdout.strip(),
    }


def cold_api_start(db_path: Path, timeout_seconds: int = 45) -> dict:
    """Start a real local Uvicorn process, poll readiness, and report its OS peak RSS."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    env.update({"PYTHONPATH": os.pathsep.join([str(ROOT / "src"), env.get("PYTHONPATH", "")]),
                "NEWSRANK_DB_PATH": str(db_path), "NEWSRANK_RESULTS_PATH": str(db_path.with_name("no-results.json")),
                "NEWSRANK_METRICS_PATH": str(db_path.with_name("metrics.jsonl")),
                "NEWSRANK_PUBLIC_DEMO": "false", "NEWSRANK_ENV": "development", "NEWSRANK_CORS_ORIGINS": "",
                "NEWSRANK_SESSION_SECRET": "", "NEWSRANK_SHADOW_ENABLED": "false"})
    command = [sys.executable, "-m", "uvicorn", "newsrank.api:app", "--host", "127.0.0.1",
               "--port", str(port), "--limit-concurrency", "32"]
    start = time.perf_counter()
    process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}/api/ready"
    rss_samples = []
    status = "timeout"
    try:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if process.poll() is not None:
                status = "process_exited"
                break
            rss = peak_rss_mb(process.pid)
            if rss is not None:
                rss_samples.append(rss)
            try:
                with urllib.request.urlopen(url, timeout=1) as response:
                    if response.status == 200:
                        status = "ready"
                        break
            except (urllib.error.URLError, TimeoutError, OSError):
                time.sleep(0.05)
        elapsed = round(time.perf_counter() - start, 3) if status == "ready" else None
        for _ in range(3):
            try:
                with urllib.request.urlopen(url, timeout=2) as response:
                    response.read()
            except (urllib.error.URLError, TimeoutError, OSError):
                break
            rss = peak_rss_mb(process.pid)
            if rss is not None:
                rss_samples.append(rss)
        final_rss = peak_rss_mb(process.pid)
        if final_rss is not None:
            rss_samples.append(final_rss)
        return {"status": status, "cold_start_to_ready_seconds": elapsed,
                "peak_rss_mb": max(rss_samples) if rss_samples else None,
                "memory_method": "OS peak resident working set (sampled during startup/readiness)"}
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def warm_api_measurement(api, articles: list[dict], iterations: int) -> dict:
    original_db, original_metrics, original_fetch = api.DB_PATH, api.METRICS_PATH, api.fetch_headlines
    with tempfile.TemporaryDirectory(prefix="newsrank-warm-", ignore_cleanup_errors=True) as temp:
        api.DB_PATH = Path(temp) / "warm.sqlite"
        api.METRICS_PATH = Path(temp) / "metrics.jsonl"
        api.fetch_headlines = lambda *_args, **_kwargs: ([dict(item, provider_name="Benchmark sample") for item in articles], "live")
        try:
            with TestClient(api.app) as client:
                for _ in range(3):
                    client.get("/api/feed", params={"profile_id": "technology", "category": "all", "limit": 10})
                samples = []
                for _ in range(iterations):
                    start = time.perf_counter()
                    response = client.get("/api/feed", params={"profile_id": "technology", "category": "all", "limit": 10})
                    response.raise_for_status()
                    samples.append((time.perf_counter() - start) * 1000)
        finally:
            api.DB_PATH, api.METRICS_PATH, api.fetch_headlines = original_db, original_metrics, original_fetch
    return {"iterations": len(samples), "p50_ms": percentile(samples, 0.5),
            "p95_ms": percentile(samples, 0.95), "candidate_source": "synthetic local sample catalog",
            "transport": "in-process FastAPI TestClient",
            "note": "Excludes TCP and news-provider network latency."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=30)
    args = parser.parse_args()
    if not 5 <= args.iterations <= 200:
        raise SystemExit("--iterations must be between 5 and 200")

    from newsrank import api, recommender
    from newsrank.lightweight_contract import FEATURES, compute_features, load_native_artifact
    from newsrank.features import article_text

    articles = recommender.load_catalog()
    history = [item["id"] for item in articles[:3]]
    ids = [str(item["id"]) for item in articles]
    by_id = {str(item["id"]): item for item in articles}
    rows = {article_id: index for index, article_id in enumerate(ids)}
    vectorizer = HashingVectorizer(n_features=2**18, alternate_sign=False, norm=None, binary=True, ngram_range=(1, 2))
    matrix = vectorizer.transform([article_text(item) for item in articles])
    document_frequency = np.asarray((matrix > 0).sum(axis=0)).ravel()
    benchmark_at = datetime.now(timezone.utc)
    prior = {article_id: {"first_seen": benchmark_at - timedelta(hours=12), "clicks_1h": 1,
                          "clicks_6h": 2, "clicks_24h": 4, "clicks": 5, "impressions": 20}
             for article_id in ids}
    features = compute_features(articles, history, benchmark_at, articles=by_id, row_by_id=rows, matrix=matrix,
                                vectorizer=vectorizer, document_frequency=document_frequency,
                                document_count=len(articles), prior=prior)
    features = np.asarray(features, dtype=float)
    heuristic = timed(lambda: recommender.rank_articles(articles, history, len(articles), use_ranker=False), args.iterations)
    feature_timing = timed(lambda: compute_features(articles, history, benchmark_at, articles=by_id, row_by_id=rows,
                                                    matrix=matrix, vectorizer=vectorizer,
                                                    document_frequency=document_frequency,
                                                    document_count=len(articles), prior=prior), args.iterations)

    model_start = time.perf_counter()
    current_model = recommender.get_ranker_status()
    current_model_load_ms = round((time.perf_counter() - model_start) * 1000, 3)
    lightweight_path = ROOT / "artifacts" / "lightweight_ranker.txt"
    manifest_path = ROOT / "artifacts" / "lightweight_ranker_manifest.json"
    lightweight_model = None
    lightweight_state = {"status": "missing", "reason": "trusted local eight-feature artifact not found"}
    model_load_ms = None
    prediction = {"status": "unavailable", "reason": "no compatible lightweight artifact"}
    if lightweight_path.is_file() and manifest_path.is_file():
        load_start = time.perf_counter()
        try:
            lightweight_model = load_native_artifact(lightweight_path, manifest_path)
            model_load_ms = round((time.perf_counter() - load_start) * 1000, 3)
            lightweight_state = {"status": "loaded"}
            prediction = {"status": "measured", **timed(lambda: lightweight_model.predict(features), args.iterations)}
        except Exception as error:
            lightweight_state = {"status": "invalid", "reason": type(error).__name__}
            model_load_ms = round((time.perf_counter() - load_start) * 1000, 3)
            prediction = {"status": "unavailable", "reason": "artifact validation failed"}

    warm_api = warm_api_measurement(api, articles, args.iterations)

    with tempfile.TemporaryDirectory(prefix="newsrank-runtime-") as temp:
        cold = cold_api_start(Path(temp) / "cold.sqlite")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    report = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "provenance": git_provenance(),
        "scope": "synthetic original sample catalog; no MIND files, provider requests, or user histories",
        "iterations": args.iterations,
        "percentile_method": "nearest rank",
        "feature_count": len(FEATURES),
        "serving_imports": serving_import_check(),
        "existing_heuristic": heuristic,
        "shared_research_feature_generation": feature_timing,
        "current_artifact_load": {"duration_ms": current_model_load_ms, "status": current_model["status"],
                                   "reason": current_model.get("reason")},
        "lightweight_artifact_load": {**lightweight_state, "duration_ms": model_load_ms},
        "lightweight_prediction": prediction,
        "warm_api_feed": warm_api,
        "cold_api_process": cold,
        "limitations": ["Synthetic local request timings exclude live provider network time.",
                        "Research feature computation is measured separately and is not qualified for live serving.",
                        "No model prediction is reported unless a compatible trusted local eight-feature artifact exists."],
    }
    output = ROOT / "data" / "results" / "runtime_benchmark" / run_id / "report.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"run_id": run_id, "report": "data/results/runtime_benchmark/<run-id>/report.json",
                      "heuristic": heuristic, "feature_generation": feature_timing, "current_artifact": current_model,
                      "serving_imports": report["serving_imports"],
                      "lightweight_model": {**lightweight_state, "duration_ms": model_load_ms},
                      "lightweight_prediction": prediction, "warm_api": warm_api, "cold_api": cold}, indent=2))


if __name__ == "__main__":
    main()
