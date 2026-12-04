import numpy as np

from newsrank.lightweight_contract import VERSION
from newsrank.shadow_diagnostics import compare_shadow


def test_disabled_and_unqualified_never_invoke_model():
    def fail(_):
        raise AssertionError("must not be invoked")
    assert compare_shadow([1], [[0] * 8], fail)["status"] == "disabled"
    assert compare_shadow([1], [[0] * 8], fail, enabled=True)["status"] == "unavailable"


def test_bounded_comparison_and_failure():
    options = dict(enabled=True, model_version="test", contract_version=VERSION,
                   compatible=True, has_history=True, k=1)
    result = compare_shadow([2, 1], [[0] * 8] * 2, lambda _: [0, 1], **options)
    assert result["status"] == "compared"
    assert result["top_k_overlap"] == 0
    assert result["mean_absolute_rank_change"] == 1
    assert "scores" not in result
    assert compare_shadow([2, 1], [[0] * 8] * 2, lambda _: [np.nan, 1], **options)["reason"] == "invalid_prediction"
    assert compare_shadow([1] * 101, [[0] * 8] * 101, lambda _: [1] * 101, **options)["reason"] == "invalid_inputs"
