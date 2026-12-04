import json

from newsrank import research_evidence as evidence


def test_selected_reports_validate_and_do_not_expose_private_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "ROOT", tmp_path)
    run_id = "20261203T055504Z_af04e9d2"
    path = tmp_path / "model_comparison" / run_id
    path.mkdir(parents=True)
    (path / "progress.json").write_text(json.dumps({"run_id": run_id, "status": "completed"}))
    metrics = {name: 0.5 for name in evidence.METRICS}
    report = {"run_id": run_id, "provenance": {"commit": "a" * 40, "working_tree_clean": True},
              "split_metrics": {"test": {"models": {f"model_{i}": metrics for i in range(9)}}},
              "secret": "private", "local_path": "private"}
    (path / "report.json").write_text(json.dumps(report))
    result = evidence.research_evidence()
    assert result["original"]["status"] == "ready"
    assert "private" not in json.dumps(result)
    assert result["expanded"]["status"] == "missing"
    report["split_metrics"]["test"]["models"]["model_0"]["auc"] = float("nan")
    (path / "report.json").write_text(json.dumps(report))
    assert evidence.research_evidence()["original"]["status"] == "invalid"


def test_untrusted_run_id_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "ROOT", tmp_path)
    monkeypatch.setenv("NEWSRANK_ORIGINAL_RUN_ID", "../../secret")
    assert evidence.research_evidence()["original"]["status"] == "invalid"
