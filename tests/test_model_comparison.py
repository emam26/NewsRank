import numpy as np

from newsrank import model_comparison


def test_tuner_keeps_smaller_round_count_when_validation_has_no_clicks(monkeypatch):
    class FakeRanker:
        def __init__(self, rounds):
            self.rounds = rounds

        def predict(self, features):
            return np.zeros(len(features))

    monkeypatch.setattr(
        model_comparison,
        "_fit",
        lambda name, groups, rounds=None: FakeRanker(rounds),
    )
    group = {"labels": np.array([0, 0]), "article_ids": ["N1", "N2"], "features": np.zeros((2, 3))}

    selected, rounds, score, _ = model_comparison._fit_rounds(
        "lightgbm_lambdarank", [group], [group]
    )

    assert selected.rounds == rounds == 60
    assert score == -1.0
