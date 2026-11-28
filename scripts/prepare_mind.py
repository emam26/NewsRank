from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def copy_tables(archive_path: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        for table in ("news.tsv", "behaviors.tsv"):
            matches = [name for name in archive.namelist() if name.endswith("/" + table) or name == table]
            if not matches:
                raise FileNotFoundError(f"{table} was not found in {archive_path}")
            target = destination / table
            target.write_bytes(archive.read(matches[0]))


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy the two MIND-small tables needed by NewsRank from accepted dataset archives.")
    parser.add_argument("--train-zip", type=Path, required=True)
    parser.add_argument("--validation-zip", type=Path, required=True)
    parser.add_argument("--i-accepted-microsoft-research-terms", action="store_true", help="Confirm you accepted Microsoft's research license terms yourself.")
    args = parser.parse_args()
    if not args.i_accepted_microsoft_research_terms:
        parser.error("Accept the dataset license on the official MIND site first, then pass --i-accepted-microsoft-research-terms.")
    copy_tables(args.train_zip, ROOT / "data" / "raw" / "train")
    copy_tables(args.validation_zip, ROOT / "data" / "raw" / "validation")
    print("Copied news.tsv and behaviors.tsv to data/raw. The original archives remain where they are.")


if __name__ == "__main__":
    main()
