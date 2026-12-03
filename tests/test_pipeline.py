from newsrank.pipeline import parse_impressions
from newsrank import pipeline
import pandas as pd
import pytest


def test_parse_impressions_keeps_labels_and_groups():
    assert parse_impressions("N10-0 N11-1") == [("N10", 0), ("N11", 1)]


def test_ingest_exports_versioned_tables_without_nested_parse_column(tmp_path, monkeypatch):
    root = tmp_path / "data"
    for split, day in (("train", "15"), ("validation", "16")):
        folder = root / "raw" / split
        folder.mkdir(parents=True)
        (folder / "news.tsv").write_text(
            "N1\ttechnology\tai\tAI teams\tTools for teams\t\t[]\t[]\n"
            "N2\tsports\tcricket\tCricket final\tA close finish\t\t[]\t[]\n", encoding="utf-8")
        (folder / "behaviors.tsv").write_text(
            f"1\tU1\t11/{day}/2019 10:00:00 AM\t\tN1-1 N2-0\n", encoding="utf-8")
    monkeypatch.setattr(pipeline, "DATA", root)
    pipeline.ingest()
    saved = pd.read_parquet(root / "processed" / "v1" / "train_behaviors.parquet")
    assert len(saved) == 1
    assert "parsed_impressions" not in saved


def test_historical_features_do_not_use_same_timestamp_clicks():
    train = pd.DataFrame([
        {"timestamp": pd.Timestamp("2019-11-15 10:00"), "impression_id": "1", "user_id": "U1", "history": "", "parsed_impressions": [("N1", 1), ("N2", 0)]},
        {"timestamp": pd.Timestamp("2019-11-15 10:00"), "impression_id": "2", "user_id": "U2", "history": "", "parsed_impressions": [("N1", 0), ("N3", 1)]},
    ])
    validation = pd.DataFrame([
        {"timestamp": pd.Timestamp("2019-11-16 10:00"), "impression_id": "3", "user_id": "U1", "history": "N1", "parsed_impressions": [("N1", 0), ("N2", 1)]},
    ])
    articles = pd.DataFrame([
        {"id": "N1", "category": "technology", "title": "AI systems learn", "abstract": "tools for teams"},
        {"id": "N2", "category": "technology", "title": "AI teams build", "abstract": "systems and tools"},
        {"id": "N3", "category": "sports", "title": "Cricket final", "abstract": "a close match"},
    ])
    groups, retrieval, _ = pipeline.build_groups(train, validation, articles)
    assert groups["train"][0]["features"][0, 0] == 0
    assert groups["train"][1]["features"][0, 0] == 0
    assert groups["validation"][0]["features"][0, 0] > 0
    assert retrieval["eligible_fraction"] == 1.0


def test_24_hour_popularity_includes_cutoff_then_expires():
    start = pd.Timestamp("2019-11-15 10:00:00")
    train = pd.DataFrame([
        {"timestamp": start, "impression_id": "1", "user_id": "U1", "history": "",
         "parsed_impressions": [("N1", 1), ("N2", 0)]},
    ])
    validation = pd.DataFrame([
        {"timestamp": start + pd.Timedelta(hours=24), "impression_id": "2", "user_id": "U1", "history": "N1",
         "parsed_impressions": [("N1", 0), ("N2", 1)]},
        {"timestamp": start + pd.Timedelta(hours=24, seconds=1), "impression_id": "3", "user_id": "U1", "history": "N1 N2",
         "parsed_impressions": [("N1", 0), ("N2", 0)]},
    ])
    articles = pd.DataFrame([
        {"id": "N1", "category": "technology", "title": "AI systems learn"},
        {"id": "N2", "category": "sports", "title": "Cricket final"},
    ])

    groups, _, _ = pipeline.build_groups(train, validation, articles)

    at_cutoff = groups["validation"][0]["features"][:, 0]
    after_cutoff = groups["validation"][1]["features"][:, 0]
    assert at_cutoff[0] == pytest.approx(0.69314718056)
    assert at_cutoff[1] == pytest.approx(0.0)
    assert after_cutoff[0] == pytest.approx(0.0)
    assert after_cutoff[1] == pytest.approx(0.69314718056)


def test_ranking_export_writes_one_row_per_candidate(tmp_path):
    group = {
        "impression_id": "8", "user_id": "U8", "timestamp": "2019-11-16T10:00:00",
        "article_ids": ["N1", "N2"], "labels": [1, 0],
        "features": [[0.5, 0.2, 1.0], [0.0, 0.1, 0.0]],
    }
    path = tmp_path / "ranking.parquet"
    pipeline._write_ranking_rows([group], path)
    rows = pd.read_parquet(path)
    assert list(rows["article_id"]) == ["N1", "N2"]
    assert list(rows["label"]) == [1, 0]
    assert list(rows["impression_id"]) == ["8", "8"]


def test_retrieval_sample_never_exceeds_its_cap():
    selected = pipeline._evenly_spaced_positions(1500, limit=1000)
    assert len(selected) == 1000
    assert min(selected) == 0
    assert max(selected) == 1499


def test_input_hashes_keep_split_qualified_names(tmp_path):
    root = tmp_path / "data"
    paths = []
    for split in ("train", "validation"):
        folder = root / "raw" / split
        folder.mkdir(parents=True)
        for name in ("news.tsv", "behaviors.tsv"):
            path = folder / name
            path.write_text(f"{split}:{name}", encoding="utf-8")
            paths.append(path)

    hashes = pipeline._digest(paths, relative_to=root)

    assert set(hashes) == {
        "raw/train/news.tsv", "raw/train/behaviors.tsv",
        "raw/validation/news.tsv", "raw/validation/behaviors.tsv",
    }
    assert all(len(item["sha256"]) == 64 and item["size_bytes"] > 0 for item in hashes.values())


def test_model_comparison_requires_the_users_license_confirmation():
    from newsrank.model_comparison import run

    with pytest.raises(ValueError, match="accept Microsoft's research license"):
        run()
