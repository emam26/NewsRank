import hashlib
import json

from newsrank import recommender
from newsrank.features import FEATURE_CONTRACT_VERSION, FEATURE_NAMES


def test_ranker_handles_empty_candidate_pool():
    assert recommender.rank_articles([], [], limit=10) == []


def test_ranker_is_missing_until_a_manifest_and_artifact_exist(tmp_path, monkeypatch):
    monkeypatch.setattr(recommender, "MODEL_PATH", tmp_path / "ranker.txt")
    monkeypatch.setattr(recommender, "MODEL_MANIFEST_PATH", tmp_path / "ranker_manifest.json")
    recommender._load_ranker.cache_clear()

    assert recommender.get_ranker_status()["status"] == "missing"
    assert recommender.get_ranker_status()["reason"] == "artifact_missing"

    recommender._load_ranker.cache_clear()


def test_ranker_rejects_corrupt_or_mismatched_artifact(tmp_path, monkeypatch):
    model_path = tmp_path / "ranker.txt"
    model_path.write_bytes(b"not a LightGBM model")
    digest = hashlib.sha256(model_path.read_bytes()).hexdigest()
    manifest_path = tmp_path / "ranker_manifest.json"
    manifest_path.write_text(json.dumps({
        "schema_version": 1,
        "artifact_id": digest,
        "format": "lightgbm_text",
        "model_file": model_path.name,
        "sha256": digest,
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "features": list(FEATURE_NAMES),
    }), encoding="utf-8")
    monkeypatch.setattr(recommender, "MODEL_PATH", model_path)
    monkeypatch.setattr(recommender, "MODEL_MANIFEST_PATH", manifest_path)
    recommender._load_ranker.cache_clear()

    assert recommender.get_ranker_status()["status"] == "invalid"
    assert recommender.get_ranker_status()["reason"].startswith("load_error:")

    recommender._load_ranker.cache_clear()
