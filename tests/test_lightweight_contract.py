import json
from datetime import datetime, timedelta

import numpy as np
import pytest

from newsrank.lightweight_contract import FEATURES, assemble, load_native_artifact, popularity_row


def test_prior_state_and_feature_order():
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
