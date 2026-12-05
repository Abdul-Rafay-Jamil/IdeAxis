"""Like-for-like comparison of candidates on a human-referenced benchmark (aggregates only).

The headline MAE of ``m10_benchmark_report`` is taken over the rows each model happened to
answer in a schema-valid way, so two models are scored on different, unequal subsets. This
module reports, for the same raw outputs:

* coverage: of the requests where the human gave a score, how many each model answered with a
  schema-valid score, with a score in an invalid output, by abstaining, or not at all;
* each model on its own rows and both models on the rows **both** answered, strict (schema
  valid) and lenient (any readable numeric score, which is what constrained decoding in M10
  serving would keep, because it removes the citation-count failure);
* fixed constant guesses (3 and 4) on the same rows, so that an error figure has a floor to
  be read against;
* per dimension, per evidence count and abstention behaviour.

The output holds counts and rates only: no model text, evidence or request content.

    python -m scripts.m10_benchmark_compare --bundle <labelled bundle> \
        --raw raw-<sha>-a.jsonl raw-<sha>-b.jsonl --out evidence/m10/<name>-compare.json
"""

import argparse
import json
import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from scripts.m10_benchmark_report import load_bundle_rows, reassess

SCHEMA = "ideaxis.m10.benchmark-compare/1"
CONSTANTS = (3.0, 4.0)

Row = Mapping[str, Any]


def _strict(row: Row) -> bool:
    return bool(row["schema_valid"]) and not row.get("abstain") and row.get("score") is not None


def _lenient(row: Row) -> bool:
    return bool(row["parseable"]) and not row.get("abstain") and row.get("score") is not None


def _errors(rows: Sequence[Row]) -> list[float]:
    return [float(r["score"]) - float(r["target"]["score"]) for r in rows]


def _stats(errors: Sequence[float]) -> dict[str, Any] | None:
    if not errors:
        return None
    within = sum(abs(e) <= 1 for e in errors)
    return {
        "n": len(errors),
        "mae": round(statistics.mean(abs(e) for e in errors), 3),
        "mean_signed_error": round(statistics.mean(errors), 3),
        "within_1": {"n": within, "of": len(errors), "rate": round(within / len(errors), 4)},
    }


def _constant(rows: Sequence[Row], value: float) -> dict[str, Any] | None:
    return _stats([value - float(r["target"]["score"]) for r in rows])


UNRECORDED = "unrecorded"


def prompt_versions(rows: Sequence[Row]) -> dict[str, list[str]]:
    """Prompt versions seen per candidate. A row from before versions were recorded counts as
    ``unrecorded``, which is never assumed equal to a named version."""
    found: dict[str, set[str]] = {}
    for r in rows:
        found.setdefault(str(r["candidate"]), set()).add(str(r.get("prompt_version", UNRECORDED)))
    return {n: sorted(v) for n, v in found.items()}


def compare(rows: Sequence[Row], *, allow_mixed_prompts: bool = False) -> dict[str, Any]:
    """``rows`` are reassessed rows of several candidates (with ``request_key`` and ``target``).

    Results from different prompt versions are different experiments. By default they are
    refused; with ``allow_mixed_prompts`` the output is marked ``prompt_versions_differ`` so a
    cross-prompt table can never pass for a like-for-like one.
    """
    versions = prompt_versions(rows)
    distinct = {v for vs in versions.values() for v in vs}
    if len(distinct) > 1 and not allow_mixed_prompts:
        raise ValueError(
            f"candidates ran different prompt versions {versions}; compare like with like, "
            "or pass --allow-mixed-prompts to label the comparison as cross-prompt"
        )
    names = list(dict.fromkeys(str(r["candidate"]) for r in rows))
    table: dict[str, dict[str, Row]] = {n: {} for n in names}
    for row in rows:
        key = str(row["request_key"])
        if key in table[str(row["candidate"])]:
            raise ValueError(f"{row['candidate']}: request {key} appears twice")
        table[str(row["candidate"])][key] = row
    keys = set.intersection(*(set(t) for t in table.values()))
    if any(set(t) != keys for t in table.values()):
        raise ValueError("candidates were not run on identical requests")
    if any(not isinstance(table[names[0]][k].get("target"), dict) for k in keys):
        raise ValueError("every request needs a human reference")
    ordered = sorted(keys)
    human = {k: table[names[0]][k]["target"] for k in ordered}
    numeric = [k for k in ordered if not human[k].get("abstain")]
    abstains = [k for k in ordered if human[k].get("abstain")]

    def pick(name: str, ks: Sequence[str], test: Any) -> list[Row]:
        return [table[name][k] for k in ks if test(table[name][k])]

    coverage = {}
    for n in names:
        rs = [table[n][k] for k in numeric]
        coverage[n] = {
            "schema_valid_score": sum(_strict(r) for r in rs),
            "score_in_schema_invalid_output": sum(_lenient(r) and not _strict(r) for r in rs),
            "abstained": sum(bool(r.get("abstain")) for r in rs),
            "no_score": sum(not _lenient(r) and not r.get("abstain") for r in rs),
            "of": len(rs),
        }
    result: dict[str, Any] = {
        "schema": SCHEMA,
        "candidates": names,
        "prompt_versions": versions,
        "prompt_versions_differ": len(distinct) > 1,
        "requests": len(ordered),
        "human_score_rows": len(numeric),
        "human_abstain_rows": len(abstains),
        "reference_grade_blind_rows": sum(bool(human[k].get("blind")) for k in ordered),
        "coverage_of_human_scored_rows": coverage,
    }
    for label, test in (("strict_schema_valid", _strict), ("lenient_any_readable_score", _lenient)):
        common = [k for k in numeric if all(test(table[n][k]) for n in names)]
        common_rows = {n: [table[n][k] for k in common] for n in names}
        block: dict[str, Any] = {
            "own_rows": {n: _stats(_errors(pick(n, numeric, test))) for n in names},
            "common_rows": {"n": len(common)} | {n: _stats(_errors(common_rows[n])) for n in names},
            "constants_on_common_rows": {
                f"always_{c:g}": _constant(common_rows[names[0]], c) for c in CONSTANTS
            },
            "constants_on_all_human_scored_rows": {
                f"always_{c:g}": _constant([table[names[0]][k] for k in numeric], c)
                for c in CONSTANTS
            },
        }
        result[label] = block
    dims = sorted({str(table[names[0]][k]["dimension"]) for k in ordered})
    per_dimension: dict[str, Any] = {}
    for d in dims:
        dk = [k for k in numeric if table[names[0]][k]["dimension"] == d]
        per_dimension[d] = {
            "human_score_rows": len(dk),
            "human_mean": round(statistics.mean(float(human[k]["score"]) for k in dk), 2)
            if dk
            else None,
        } | {
            n: {
                "strict": _stats(_errors(pick(n, dk, _strict))),
                "lenient": _stats(_errors(pick(n, dk, _lenient))),
            }
            for n in names
        }
    result["per_dimension"] = per_dimension
    evidence_counts = sorted({int(table[names[0]][k]["evidence_supplied"]) for k in ordered})
    result["by_evidence_count_lenient"] = {
        str(e): {
            "human_score_rows": len(ek),
            **{n: _stats(_errors(pick(n, ek, _lenient))) for n in names},
        }
        for e in evidence_counts
        for ek in [[k for k in numeric if int(table[names[0]][k]["evidence_supplied"]) == e]]
    }
    abstention: dict[str, Any] = {}
    for n in names:
        by_evidence: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for k in numeric:
            row = table[n][k]
            cell = by_evidence[str(int(row["evidence_supplied"]))]
            cell[0] += bool(row.get("abstain"))
            cell[1] += 1
        abstention[n] = {
            "abstained_on_human_abstain_rows": {
                "n": sum(bool(table[n][k].get("abstain")) for k in abstains),
                "of": len(abstains),
            },
            "abstained_where_human_scored": {
                "n": sum(bool(table[n][k].get("abstain")) for k in numeric),
                "of": len(numeric),
            },
            "abstained_where_human_scored_by_evidence_count": {
                e: {"n": a, "of": t} for e, (a, t) in sorted(by_evidence.items())
            },
        }
    result["abstention"] = abstention
    result["same_abstain_decision_on"] = {
        "n": sum(len({bool(table[n][k].get("abstain")) for n in names}) == 1 for k in ordered),
        "of": len(ordered),
    }
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--raw", type=Path, nargs="+", required=True)
    parser.add_argument("--max-new-tokens", type=int, default=400)
    parser.add_argument("--allow-mixed-prompts", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    bundle = load_bundle_rows(args.bundle)
    rows: list[dict[str, Any]] = []
    for path in args.raw:
        raw = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        rows += reassess(raw, bundle, args.max_new_tokens)
    text = json.dumps(compare(rows, allow_mixed_prompts=args.allow_mixed_prompts), indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
