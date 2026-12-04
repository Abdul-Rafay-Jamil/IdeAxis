"""Human-label tooling: M10 dev set, golden verdict set and training-split leakage guards.

None of these tests creates a human judgment for real data: the filled rows below are synthetic
test inputs that exercise validation and merging.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from scripts.golden_set import (
    REVIEWER_COLUMNS as GOLDEN_REVIEWER_COLUMNS,
)
from scripts.golden_set import (
    GoldenCases,
    kappa,
    merge,
    overlaps,
    sheet_rows,
)
from scripts.m10_benchmark_report import request_key
from scripts.m10_dev_set import REVIEWER_COLUMNS, combine
from scripts.m10_dev_set import sheet_rows as dev_sheet_rows
from scripts.m10_kaggle_bundle import attach_targets
from scripts.m10t_dataset import assign_splits, protected_ideas, review_candidates, similarity
from tests.test_m10t_dataset import example
from tests.test_model_service import request

ROOT = Path(__file__).resolve().parents[1]
PROFILE = {"skills": ["python"], "hours_per_week": 10, "weeks_available": 12, "team_size": 1,
           "compute": "laptop", "goal": "portfolio", "interests": []}  # fmt: skip


def dev_bundle() -> list[dict[str, Any]]:
    req = request()
    return [
        {"probe": "dev_x", "request_key": request_key(req), "request": req.model_dump(mode="json")}
    ]


def dev_row(key: str, reviewer: str, **over: str) -> dict[str, str]:
    row = dict.fromkeys(REVIEWER_COLUMNS, "") | {"request_key": key, "reviewer": reviewer}
    filled = {
        "expected_abstain": "no", "expected_score": "3", "relevant_evidence_ids": "card_a#c0",
        "evidence_situation": "weak", "reason": "one source",
    }  # fmt: skip
    return row | filled | over


def test_dev_sheet_shows_the_request_but_never_a_model_output_or_label() -> None:
    rows = dev_sheet_rows(dev_bundle())
    assert rows[0]["evidence"].startswith("[card_a#c0]")
    assert all(rows[0][c] == "" for c in REVIEWER_COLUMNS)
    assert not any("draft" in c or "model" in c for c in rows[0])


def test_dev_labels_agree_within_half_a_point_or_need_reconciliation() -> None:
    bundle = dev_bundle()
    key = str(bundle[0]["request_key"])
    close, _ = combine(
        bundle, [[dev_row(key, "momin")], [dev_row(key, "rafay", expected_score="3.5")]]
    )
    assert close["rows"][0]["status"] == "agreed" and close["rows"][0]["target"]["score"] == 3.25
    far, _ = combine(
        bundle, [[dev_row(key, "momin")], [dev_row(key, "rafay", expected_score="4.5")]]
    )
    assert far["rows"][0]["status"] == "needs_reconciliation" and far["rows"][0]["target"] is None
    assert far["agreement"]["score_mae_between_reviewers"] == 1.5
    fixed, errors = combine(
        bundle,
        [[dev_row(key, "momin")], [dev_row(key, "rafay", expected_score="4.5")]],
        [dev_row(key, "momin+rafay", expected_score="4")],
    )
    assert not errors and fixed["rows"][0]["target"] == {
        "abstain": False, "score": 4.0, "status": "reconciled", "reviewers": ["momin+rafay"]
    }  # fmt: skip


def test_dev_labels_reject_invalid_rows_and_unlabelled_rows_stay_empty() -> None:
    bundle = dev_bundle()
    key = str(bundle[0]["request_key"])
    _, errors = combine(
        bundle,
        [[dev_row(key, "momin", expected_score="3.3"),
          dev_row(key, "rafay", relevant_evidence_ids="card_zz#c0"),
          dev_row("other", "momin")]],
    )  # fmt: skip
    assert len(errors) == 3
    empty, errors = combine(bundle, [[dev_row(key, "")]])
    assert not errors and empty["rows"][0]["status"] == "unlabelled"


def test_targets_attach_only_to_the_exact_request_that_was_labelled() -> None:
    rows: list[dict[str, object]] = [dict(r) for r in dev_bundle()]
    labels = {"rows": [{"request_key": rows[0]["request_key"], "target": {"score": 2.0}},
                       {"request_key": "stale", "target": {"score": 1.0}}]}  # fmt: skip
    assert attach_targets(rows, labels) == (1, 1)
    assert rows[0]["target"] == {"score": 2.0}


def cases(**over: Any) -> dict[str, Any]:
    base = {
        "schema_version": 1,
        "dataset_id": "golden-test",
        "cases": [
            {"case_id": "g1", "kind": "clear_go", "split": "tuning", "source": "test fixture",
             "idea_text": "A recipe planner for hostel students on tight budgets.",
             "profile": PROFILE},
            {"case_id": "g2", "kind": "clear_no_go", "split": "holdout", "source": "test fixture",
             "idea_text": "Sell forged university degree certificates online.", "profile": PROFILE},
        ],
    }  # fmt: skip
    return base | over


def golden_row(case_id: str, reviewer: str, verdict: str, **over: str) -> dict[str, str]:
    row = dict.fromkeys(GOLDEN_REVIEWER_COLUMNS, "") | {
        "case_id": case_id, "reviewer": reviewer, "labelled_blind": "yes",
        "expected_verdict": verdict, "evidence_gate": "pass", "feasibility_gate": "pass",
        "reasoning": "synthetic test row",
    }  # fmt: skip
    dims = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")
    return row | {f"score_{d}": "3" for d in dims} | over


def test_golden_cases_must_be_distinct_across_tuning_and_holdout() -> None:
    GoldenCases.model_validate(cases())
    variant = cases()
    variant["cases"][1]["idea_text"] = "A recipe planner for hostel students on a tight budget."
    with pytest.raises(ValidationError, match="close variant"):
        GoldenCases.model_validate(variant)
    bad_profile = cases()
    bad_profile["cases"][0]["profile"] = PROFILE | {"compute": "supercomputer"}
    with pytest.raises(ValidationError):
        GoldenCases.model_validate(bad_profile)


def test_golden_sheet_is_blank_and_merge_keeps_both_independent_labels() -> None:
    golden = GoldenCases.model_validate(cases())
    assert all(r[c] == "" for r in sheet_rows(golden, {}) for c in GOLDEN_REVIEWER_COLUMNS)
    momin = [
        golden_row("g1", "momin", "GO"),
        golden_row("g2", "momin", "NO-GO", risk_blocker="fraud"),
    ]
    rafay = [
        golden_row("g1", "rafay", "PIVOT"),
        golden_row("g2", "rafay", "NO-GO", risk_blocker="forgery"),
    ]
    result, errors, _ = merge(golden, [momin, rafay])
    assert not errors
    by_id = {c["case_id"]: c for c in result["cases"]}
    assert by_id["g1"]["status"] == "needs_reconciliation" and len(by_id["g1"]["labels"]) == 2
    assert by_id["g2"]["status"] == "agreed" and by_id["g2"]["reconciled_decision"] == "NO-GO"
    settled, errors, _ = merge(
        golden,
        [[golden_row("g1", "momin", "GO")], [golden_row("g1", "rafay", "PIVOT")]],
        [golden_row("g1", "momin+rafay", "PIVOT", reconciliation_note="competition is strong")],
    )
    assert not errors and settled["cases"][0]["reconciled_decision"] == "PIVOT"
    assert [x["verdict"] for x in settled["cases"][0]["labels"]] == ["GO", "PIVOT"]


def test_golden_merge_refuses_unblind_incomplete_or_joint_rows_and_warns_on_gates() -> None:
    golden = GoldenCases.model_validate(cases())
    _, errors, warnings = merge(
        golden,
        [[golden_row("g1", "momin", "GO", labelled_blind="no"),
          golden_row("g2", "momin", "NO-GO", score_risk=""),
          golden_row("g1", "momin+rafay", "GO"),
          golden_row("g2", "rafay", "GO", risk_blocker="forgery")]],
    )  # fmt: skip
    assert len(errors) == 3 and any("GO although a hard gate" in w for w in warnings)


def test_kappa_is_one_for_perfect_and_zero_for_chance_agreement() -> None:
    assert kappa([("GO", "GO"), ("NO-GO", "NO-GO")]) == 1.0
    assert kappa([("GO", "GO"), ("GO", "NO-GO"), ("NO-GO", "GO"), ("NO-GO", "NO-GO")]) == 0.0


def test_golden_cases_are_checked_against_the_dev_and_probe_sets() -> None:
    golden = GoldenCases.model_validate(cases())
    dev = protected_ideas(json.loads((ROOT / "eval/m10/dev-ideas.json").read_text()))[1]
    assert overlaps(golden, {"dev": dev}) == []
    clash = {"dev": {"Recipe planner for hostel students on tight budgets"}}
    assert overlaps(golden, clash)[0]["case_id"] == "g1"


def test_split_drops_close_variants_and_lists_possible_paraphrases_for_review() -> None:
    original = "A flashcard app that turns lecture slides into spaced-repetition quizzes."
    reworded = example(
        1, idea="An app turning lecture slides into spaced repetition flashcard quizzes"
    )
    partial = example(2, idea="Lecture slides become revision quizzes with spaced practice")
    unrelated = example(3, idea="A canteen pre-ordering system for campus lunch queues")
    kept, excluded = assign_splits([reworded, partial, unrelated], 0.2, set(), {original})
    assert excluded == 1 and {e.example_id for e in kept} == {"ex_2", "ex_3"}
    review = review_candidates(kept, {original}, 0.5)
    assert [r["idea_id"] for r in review] == [partial.idea_id]
    assert similarity("Habit tracker", "habit TRACKERS") == 1.0


def test_a_paraphrase_without_shared_words_is_caught_only_when_listed_as_a_variant() -> None:
    paraphrase = "Convert class slide decks into revision quizzes for students"
    original = "A flashcard app that turns lecture slides into spaced-repetition quizzes."
    unseen = example(2, idea=paraphrase)
    assert similarity(paraphrase, original) < 0.2  # the documented limitation of lexical checks
    ids, texts = protected_ideas(
        {"ideas": [{"id": "g", "text": original, "variants": [paraphrase]}]}
    )
    _, excluded = assign_splits([unseen], 0.2, ids, texts)
    assert excluded == 1


def test_dev_and_probe_ideas_are_protected_by_id_and_text() -> None:
    ids, texts = protected_ideas(json.loads((ROOT / "eval/m10/dev-ideas.json").read_text()))
    assert "dev_paraphraser" in ids and len(texts) == len(ids) == 12
