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


def agreement(pairs: list[tuple[int, int]]) -> dict[str, float | int]:
    """Compare first-pass and second-reviewer grades for the same rows.

    ``exact``: identical grade. ``relevance``: both agree on relevant (1 or 2) versus not (0).
    """
    total = len(pairs)
    exact = sum(1 for a, b in pairs if a == b)
    relevance = sum(1 for a, b in pairs if (a > 0) == (b > 0))
    return {"rows": total, "exact": exact, "relevance": relevance}
