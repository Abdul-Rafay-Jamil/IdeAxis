"""Reading human grades from the CSV grading sheets."""

import csv
from pathlib import Path

VALID = {"0", "1", "2"}


def read_grades(sheets: list[Path]) -> tuple[dict[str, dict[str, int]], list[str]]:
    grades: dict[str, dict[str, int]] = {}
    problems: list[str] = []
    for sheet in sheets:
        with sheet.open(encoding="utf-8-sig", newline="") as handle:
            for number, row in enumerate(csv.DictReader(handle), start=2):
                where = f"{sheet.name} row {number} ({row['query_id']} {row['card_id']})"
                value = (row["grade"] or "").strip()
                if not value:
                    problems.append(f"{where}: no grade")
                elif value not in VALID:
                    problems.append(f"{where}: grade {value!r} is not 0, 1 or 2")
                else:
                    grades.setdefault(row["query_id"], {})[row["card_id"]] = int(value)
    return grades, problems


def render(grades: dict[str, int]) -> str:
    return "{" + ", ".join(f"{card}: {grade}" for card, grade in sorted(grades.items())) + "}"
