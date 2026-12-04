"""Restore the card excerpts into copies of the grading sheets, outside the repository.

The sheets committed in ``eval/retrieval/`` keep the ``text`` column empty: the excerpts are
third-party content and their redistribution has not been confirmed (docs/data/sources.md).
Reviewers who need the text read it from the permitted local snapshot:

    python -m scripts.eval_fill_text --out E:/ideaxis-artifacts/eval-sheets-with-text

The copies are for reading and grading. Do not commit them. Grades are copied back by
``scripts.eval_import_grades`` from the sheets you pass to it; the importer ignores ``text``.
"""

import argparse
import csv
from pathlib import Path

from services.kb.local import open_knowledge_base

ROOT = Path(__file__).resolve().parents[1]
SHEETS = ("candidates-momin", "candidates-rafay", "extra-candidates", "extra-review")
TEXT_CHARS = 500


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="directory outside the repository")
    parser.add_argument("--sheets-dir", type=Path, default=ROOT / "eval/retrieval")
    args = parser.parse_args()
    out = args.out.resolve()
    if ROOT in (out, *out.parents):
        raise SystemExit("Refusing to write excerpts inside the repository. Choose another --out.")
    _, store, backend = open_knowledge_base()
    out.mkdir(parents=True, exist_ok=True)
    for name in SHEETS:
        source = args.sheets_dir / f"{name}.csv"
        with source.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = list(reader.fieldnames or [])
            rows = list(reader)
        missing = 0
        for row in rows:
            views = store.chunks([f"{row['card_id']}#c0"])
            if views:
                row["text"] = " ".join(views[0].chunk.text.split())[:TEXT_CHARS]
            else:
                missing += 1
        target = out / f"{name}.csv"
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        print(f"{target}: {len(rows)} rows, {missing} not in snapshot ({backend})")


if __name__ == "__main__":
    main()
