from __future__ import annotations

import argparse
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLES = ("news.tsv", "behaviors.tsv")


def _archive_members(archive: zipfile.ZipFile) -> dict[str, str]:
    names = archive.namelist()
    return {
        table: next((name for name in names if name == table or name.endswith("/" + table)), "")
        for table in TABLES
    }


def validate_source(source_path: Path) -> None:
    if not source_path.exists():
        raise FileNotFoundError(f"Dataset source does not exist: {source_path}")
    if source_path.is_dir():
        missing = [table for table in TABLES if not (source_path / table).is_file()]
    else:
        try:
            with zipfile.ZipFile(source_path) as archive:
                missing = [table for table, member in _archive_members(archive).items() if not member]
        except zipfile.BadZipFile as error:
            raise ValueError(f"Dataset source is not a valid ZIP or extracted directory: {source_path}") from error
    if missing:
        raise FileNotFoundError(f"{', '.join(missing)} missing from dataset source: {source_path}")


def copy_tables(source_path: Path, destination: Path) -> None:
    validate_source(source_path)
    destination.mkdir(parents=True, exist_ok=True)
    if source_path.is_dir():
        for table in TABLES:
            shutil.copyfile(source_path / table, destination / table)
        return

    with zipfile.ZipFile(source_path) as archive:
        members = _archive_members(archive)
        for table in TABLES:
            with archive.open(members[table]) as source, (destination / table).open("wb") as target:
                shutil.copyfileobj(source, target)


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare the MIND-small TSV tables needed by NewsRank.")
    parser.add_argument("--train-zip", type=Path, help="Path to MINDsmall_train.zip")
    parser.add_argument("--validation-zip", type=Path, help="Path to MINDsmall_dev.zip")
    parser.add_argument("--train-dir", type=Path, help="Extracted MINDsmall_train directory")
    parser.add_argument("--validation-dir", type=Path, help="Extracted MINDsmall_dev directory")
    parser.add_argument(
        "--i-accepted-microsoft-research-terms",
        action="store_true",
        help="Confirm you read and accepted Microsoft's research license terms yourself.",
    )
    args = parser.parse_args()
    if not args.i_accepted_microsoft_research_terms:
        parser.error("Read and accept the Microsoft Research License terms yourself before preparing MIND data.")

    def choose_source(zip_path: Path | None, directory: Path | None, split: str) -> Path:
        if (zip_path is None) == (directory is None):
            parser.error(f"Provide exactly one of --{split}-zip or --{split}-dir.")
        if zip_path is not None:
            return zip_path
        if directory is not None:
            return directory
        raise AssertionError("unreachable")

    train_source = choose_source(args.train_zip, args.train_dir, "train")
    validation_source = choose_source(args.validation_zip, args.validation_dir, "validation")
    try:
        validate_source(train_source)
        validate_source(validation_source)
        copy_tables(train_source, ROOT / "data" / "raw" / "train")
        copy_tables(validation_source, ROOT / "data" / "raw" / "validation")
    except (FileNotFoundError, OSError, ValueError, zipfile.BadZipFile) as error:
        parser.error(str(error))
    print("Prepared news.tsv and behaviors.tsv under data/raw. Source files were left unchanged.")


if __name__ == "__main__":
    main()
