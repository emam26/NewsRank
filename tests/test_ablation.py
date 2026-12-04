"""Synthetic tests for explicit feature removal; no licensed data or model downloads."""
import numpy as np
import pytest

from newsrank.ablation import ALL_FEATURES, POPULARITY, SEMANTIC, VARIANTS, feature_matrix, run
from newsrank.experiment_features import FEATURE_GROUP_NAMES
from newsrank.features import FEATURE_NAMES


def _group(offset):
    group = {"labels": [1, 0]}
    start = 0
    for key, names in {"features": FEATURE_NAMES, **FEATURE_GROUP_NAMES}.items():
        columns = np.arange(start, start + len(names), dtype=np.float32)
        group[key] = np.stack([columns + offset, columns + offset + 100])
        start += len(names)
    return group


def test_every_variant_preserves_impression_and_feature_order():
    groups = [_group(0), _group(1000)]
    expected = np.stack([np.arange(13) + offset for offset in (0, 100, 1000, 1100)])
    np.testing.assert_array_equal(feature_matrix(groups), expected)
    for names in VARIANTS.values():
        indexes = [ALL_FEATURES.index(name) for name in names]
        np.testing.assert_array_equal(feature_matrix(groups, names), expected[:, indexes])


def test_popularity_only_really_removes_personalization():
    assert VARIANTS["popularity_only"] == ("recent_popularity", *POPULARITY)
    assert len(VARIANTS["popularity_only"]) == 6
    assert not set(VARIANTS["without_popularity"]) & set(VARIANTS["popularity_only"])
    assert not set(VARIANTS["without_semantic"]) & set(SEMANTIC)
    assert len(VARIANTS["combined"]) == 13
    assert len(VARIANTS["without_semantic"]) == 11


def test_explicit_order_and_missing_unused_blocks():
    group = {"labels": [1, 0], "features": [[1, 2, 3], [4, 5, 6]]}
    np.testing.assert_array_equal(
        feature_matrix([group], ("category_interest", "recent_popularity")), [[3, 1], [6, 4]]
    )


@pytest.mark.parametrize("names", [(), ("unknown",), ("recent_popularity", "recent_popularity")])
def test_invalid_feature_names_rejected(names):
    with pytest.raises(ValueError, match="subset"):
        feature_matrix([_group(0)], names)


def test_bad_feature_block_shape_rejected():
    group = _group(0)
    group["features"] = np.zeros((1, 3))
    with pytest.raises(ValueError, match="shape"):
        feature_matrix([group])


def test_research_license_confirmation_required():
    with pytest.raises(ValueError, match="accept Microsoft's research license"):
        run()
