import sys
import zipfile

import pytest

from scripts import prepare_mind


def _write_split(folder):
    folder.mkdir(parents=True)
    (folder / "news.tsv").write_text("news data", encoding="utf-8")
    (folder / "behaviors.tsv").write_text("behavior data", encoding="utf-8")
    (folder / "entity_embedding.vec").write_text("unused", encoding="utf-8")


def _run_with_args(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["prepare_mind.py", *map(str, args)])
    prepare_mind.main()


def test_prepare_copies_only_required_tables_from_extracted_directories(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    train = tmp_path / "MINDsmall_train"
    validation = tmp_path / "MINDsmall_dev"
    _write_split(train)
    _write_split(validation)
    monkeypatch.setattr(prepare_mind, "ROOT", root)

    _run_with_args(
        monkeypatch,
        "--train-dir", train,
        "--validation-dir", validation,
        "--i-accepted-microsoft-research-terms",
    )

    assert (root / "data/raw/train/news.tsv").read_text(encoding="utf-8") == "news data"
    assert (root / "data/raw/train/behaviors.tsv").read_text(encoding="utf-8") == "behavior data"
    assert (root / "data/raw/validation/news.tsv").read_text(encoding="utf-8") == "news data"
    assert not (root / "data/raw/train/entity_embedding.vec").exists()
    assert (train / "entity_embedding.vec").is_file()


def test_prepare_keeps_zip_input_support(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    train_zip = tmp_path / "MINDsmall_train.zip"
    validation_zip = tmp_path / "MINDsmall_dev.zip"
    for archive_path, folder_name in ((train_zip, "MINDsmall_train"), (validation_zip, "MINDsmall_dev")):
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr(f"{folder_name}/news.tsv", "news data")
            archive.writestr(f"{folder_name}/behaviors.tsv", "behavior data")
    monkeypatch.setattr(prepare_mind, "ROOT", root)

    _run_with_args(
        monkeypatch,
        "--train-zip", train_zip,
        "--validation-zip", validation_zip,
        "--i-accepted-microsoft-research-terms",
    )

    assert (root / "data/raw/validation/behaviors.tsv").read_text(encoding="utf-8") == "behavior data"


def test_prepare_requires_explicit_license_acceptance(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    train = tmp_path / "MINDsmall_train"
    validation = tmp_path / "MINDsmall_dev"
    _write_split(train)
    _write_split(validation)
    monkeypatch.setattr(prepare_mind, "ROOT", root)
    monkeypatch.setattr(sys, "argv", ["prepare_mind.py", "--train-dir", str(train), "--validation-dir", str(validation)])

    with pytest.raises(SystemExit):
        prepare_mind.main()

    assert not (root / "data/raw").exists()
