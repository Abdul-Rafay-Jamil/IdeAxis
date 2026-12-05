"""Like-for-like candidate comparison (scripts/m10_benchmark_compare.py)."""

from typing import Any

import pytest

from scripts.m10_benchmark_compare import compare


def row(
    candidate: str, key: str, human: float | None, *, kind: str, score: float | None = None,
    evidence: int = 8, dimension: str = "risk",
) -> dict[str, Any]:  # fmt: skip
    """kind: strict (valid score), lenient (score in an invalid output), abstain, none."""
    return {
        "candidate": candidate, "request_key": key, "dimension": dimension,
        "evidence_supplied": evidence,
        "target": {"abstain": human is None, "score": human, "blind": False},
        "parseable": kind != "none", "schema_valid": kind in ("strict", "abstain"),
        "abstain": kind == "abstain", "score": score,
    }  # fmt: skip


def rows() -> list[dict[str, Any]]:
    a = [
        row("a", "k1", 3.0, kind="strict", score=4.0),
        row("a", "k2", 4.0, kind="lenient", score=2.0),
        row("a", "k3", 3.0, kind="abstain", evidence=0, dimension="feasibility"),
        row("a", "k4", None, kind="strict", score=3.0),
        row("a", "k5", 2.0, kind="none"),
    ]
    b = [
        row("b", "k1", 3.0, kind="strict", score=3.0),
        row("b", "k2", 4.0, kind="strict", score=5.0),
        row("b", "k3", 3.0, kind="abstain", evidence=0, dimension="feasibility"),
        row("b", "k4", None, kind="abstain"),
        row("b", "k5", 2.0, kind="strict", score=2.0),
    ]
    return a + b


def test_coverage_counts_every_human_scored_request_once() -> None:
    result = compare(rows())
    assert result["requests"] == 5 and result["human_score_rows"] == 4
    assert result["human_abstain_rows"] == 1
    assert result["coverage_of_human_scored_rows"]["a"] == {
        "schema_valid_score": 1, "score_in_schema_invalid_output": 1,
        "abstained": 1, "no_score": 1, "of": 4,
    }  # fmt: skip
    assert result["coverage_of_human_scored_rows"]["b"]["schema_valid_score"] == 3


def test_headline_subsets_differ_but_common_rows_compare_like_for_like() -> None:
    strict = compare(rows())["strict_schema_valid"]
    assert strict["own_rows"]["a"]["n"] == 1 and strict["own_rows"]["b"]["n"] == 3
    assert strict["common_rows"]["n"] == 1  # only k1 was schema valid for both
    assert strict["common_rows"]["a"]["mae"] == 1.0 and strict["common_rows"]["b"]["mae"] == 0.0
    lenient = compare(rows())["lenient_any_readable_score"]
    assert lenient["common_rows"]["n"] == 2  # k1 and k2
    assert lenient["common_rows"]["a"]["mae"] == 1.5
    assert lenient["common_rows"]["a"]["mean_signed_error"] == -0.5
    assert lenient["common_rows"]["b"]["mae"] == 0.5
    assert lenient["common_rows"]["b"]["within_1"] == {"n": 2, "of": 2, "rate": 1.0}


def test_constant_guesses_give_a_floor_on_the_same_rows() -> None:
    lenient = compare(rows())["lenient_any_readable_score"]
    assert lenient["constants_on_common_rows"]["always_3"]["mae"] == 0.5  # errors 0 and -1
    assert lenient["constants_on_common_rows"]["always_4"]["mae"] == 0.5  # errors +1 and 0
    on_all = lenient["constants_on_all_human_scored_rows"]["always_3"]
    assert on_all["n"] == 4 and on_all["mae"] == 0.5  # human 3, 4, 3, 2 -> 0, 1, 0, 1


def test_abstention_is_reported_apart_with_denominators() -> None:
    result = compare(rows())
    assert result["abstention"]["a"]["abstained_on_human_abstain_rows"] == {"n": 0, "of": 1}
    assert result["abstention"]["b"]["abstained_on_human_abstain_rows"] == {"n": 1, "of": 1}
    assert result["abstention"]["a"]["abstained_where_human_scored"] == {"n": 1, "of": 4}
    by_evidence = result["abstention"]["a"]["abstained_where_human_scored_by_evidence_count"]
    assert by_evidence == {"0": {"n": 1, "of": 1}, "8": {"n": 0, "of": 3}}
    assert result["same_abstain_decision_on"] == {"n": 4, "of": 5}
    assert result["per_dimension"]["feasibility"]["human_score_rows"] == 1


def test_candidates_must_share_requests_and_references() -> None:
    with pytest.raises(ValueError, match="identical requests"):
        compare([r for r in rows() if r["request_key"] != "k5" or r["candidate"] == "a"])
    with pytest.raises(ValueError, match="twice"):
        compare(rows() + [row("a", "k1", 3.0, kind="strict", score=3.0)])
    unlabelled = rows()
    unlabelled[0] = unlabelled[0] | {"target": None}
    with pytest.raises(ValueError, match="human reference"):
        compare(unlabelled)
