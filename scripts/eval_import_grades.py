"""Copy completed human grades from the CSV sheets into queries.human.yaml.

    python -m scripts.eval_import_grades              # checks and writes
    python -m scripts.eval_import_grades --check      # checks only

Only the `judgments` field of each query is changed. Every candidate must have a grade of 0, 1
or 2 (use --allow-partial while grading is still in progress). Query wording and filters are
never touched, and the freeze fingerprint is verified first.
"""

import argparse
import re
import sys
from pathlib import Path

from services.kb.evaluation import check_freeze, load_benchmark
from services.kb.grades import read_grades, render

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=ROOT / "eval/retrieval/queries.human.yaml")
    parser.add_argument("--sheets", type=Path, nargs="+", default=sorted(
        (ROOT / "eval/retrieval").glob("candidates-*.csv")))  # fmt: skip
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args()
    queries = load_benchmark(args.queries)
    check_freeze(queries, args.queries.with_name("FREEZE.md"))
    if not args.sheets:
        print(
            "No candidates-*.csv sheets found. Run scripts.eval_candidates first.", file=sys.stderr
        )
        return 2
    grades, problems = read_grades(args.sheets)
    known = {q.id for q in queries}
    problems += [f"unknown query id {q}" for q in grades if q not in known]
    if problems and not args.allow_partial:
        print(f"{len(problems)} problem(s):", file=sys.stderr)
        for line in problems[:40]:
            print("  " + line, file=sys.stderr)
        return 1
    graded = sum(len(v) for v in grades.values())
    print(f"{graded} grades for {len(grades)} queries; {len(problems)} candidate(s) still ungraded")
    if args.check:
        return 0
    text = args.queries.read_text(encoding="utf-8")
    for query_id, judged in grades.items():
        pattern = re.compile(rf"(\{{id: {query_id},.*?judgments: )\{{[^}}]*\}}(\}})")
        replacement = render(judged)
        text, count = pattern.subn(lambda m: f"{m.group(1)}{replacement}{m.group(2)}", text)  # noqa: B023
        if count != 1:
            print(f"could not update {query_id}", file=sys.stderr)
            return 1
    args.queries.write_text(text, encoding="utf-8")
    print(f"updated {args.queries.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
