import hashlib
import json
from datetime import datetime, timedelta

import numpy as np
import pytest

from newsrank.lightweight_contract import FEATURES, FEATURE_SPECS, VERSION, assemble, load_native_artifact, popularity_row


def test_prior_state_and_feature_order():
    assert tuple(FEATURE_SPECS) == FEATURES
    assert all(set(spec) == {"source", "formula", "window", "missing", "required_state"}
               for spec in FEATURE_SPECS.values())
    now = datetime(2026, 1, 1, 12)
    state = popularity_row(now, now - timedelta(hours=2), 1, 2, 3, 10)
    assert state == pytest.approx((2, 0, 1, 2, 4 / 30))
    assert popularity_row(now, None, 0, 0, 0, 0) == pytest.approx((0, 1, 0, 0, 0.05))
    assert len(FEATURES) == 8
    np.testing.assert_allclose(assemble([[1, 2, 3]], [state])[0], [1, 2, 3, *state])


def test_invalid_state_and_nonfinite_inputs_rejected():
    now = datetime(2026, 1, 1)
    with pytest.raises(ValueError):
        popularity_row(now, now + timedelta(seconds=1), 0, 0, 0, 0)
    with pytest.raises(ValueError):
        popularity_row(now, None, 0, 0, 2, 1)
    with pytest.raises(ValueError):
        assemble([[0, float('nan'), 0]], [[0] * 5])


def test_untrusted_or_incompatible_artifact_is_rejected(tmp_path):
    model = tmp_path / 'ranker.txt'
    model.write_text('not a model')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'schema_version': 1, 'format': 'pickle'}))
    with pytest.raises(ValueError, match='manifest'):
        load_native_artifact(model, manifest)


def test_native_model_manifest_and_checksum(tmp_path):
    import lightgbm as lgb

    x = np.arange(160, dtype=float).reshape(20, 8)
    data = lgb.Dataset(x, label=np.arange(20) % 2, feature_name=list(FEATURES))
    fitted = lgb.train({"objective": "binary", "verbosity": -1, "num_threads": 1,
                        "min_data_in_leaf": 2}, data, num_boost_round=2)
    model = tmp_path / 'ranker.txt'
    fitted.save_model(str(model))
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    details = {"schema_version": 1, "format": "lightgbm_text", "model_file": model.name,
               "features": list(FEATURES), "feature_contract_version": VERSION,
               "training_provenance": "synthetic", "data_scope": "synthetic", "license_constraints": "none",
               "model_role": "research", "qualification_status": "experimental_unqualified", "sha256": digest}
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps(details))
    loaded = load_native_artifact(model, manifest)
    np.testing.assert_allclose(loaded.predict(x), fitted.predict(x))
    details['sha256'] = '0' * 64
    manifest.write_text(json.dumps(details))
    with pytest.raises(ValueError, match='checksum'):
        load_native_artifact(model, manifest)
