from scripts.benchmark_runtime import percentile, serving_import_check, warm_api_measurement


def test_percentile_uses_nearest_rank_for_tail_latency():
    assert percentile([10, 20, 30, 40], 0.50) == 20
    assert percentile([10, 20, 30, 40], 0.95) == 40


def test_percentile_handles_empty_samples():
    assert percentile([], 0.95) is None


def test_serving_api_import_does_not_require_training_libraries():
    result = serving_import_check()
    assert result["status"] == "checked"
    assert result["loaded"] == []


def test_warm_api_benchmark_preserves_configured_database_and_metrics(tmp_path, monkeypatch):
    from newsrank import api, recommender

    database = tmp_path / "owner.sqlite"
    metrics = tmp_path / "owner-metrics.jsonl"
    database.write_bytes(b"keep database")
    metrics.write_bytes(b"keep metrics")
    monkeypatch.setattr(api, "DB_PATH", database)
    monkeypatch.setattr(api, "METRICS_PATH", metrics)
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: ([], "demo"))

    result = warm_api_measurement(api, recommender.load_catalog(), 5)

    assert result["iterations"] == 5
    assert database.read_bytes() == b"keep database"
    assert metrics.read_bytes() == b"keep metrics"
