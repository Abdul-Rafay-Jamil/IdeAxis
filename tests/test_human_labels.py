"""Human-label tooling: M10 dev set, golden verdict set and training-split leakage guards.

None of these tests creates a human judgment for real data: the filled rows below are synthetic
test inputs that exercise validation and merging.
"""

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from scripts.golden_set import (
    REVIEWER_COLUMNS as GOLDEN_REVIEWER_COLUMNS,
)
from scripts.golden_set import (
    GoldenCases,
    cases_from_slots,
    evidence_summary,
    kappa,
    merge,
    overlaps,
    plan_rows,
    sheet_rows,
    slot_progress,
)
from scripts.m10_benchmark_report import request_key
from scripts.m10_dev_set import DIMENSIONS, NOT_ASKED, REVIEWER_COLUMNS, brief, combine
from scripts.m10_dev_set import sheet_rows as dev_sheet_rows
from scripts.m10_kaggle_bundle import attach_targets
from scripts.m10t_dataset import assign_splits, protected_ideas, review_candidates, similarity
from shared.schemas.inference import ModelEvidence
from shared.schemas.verdict import Dimension
from tests.test_m10t_dataset import example
from tests.test_model_service import request

ROOT = Path(__file__).resolve().parents[1]
EIGHT_EVIDENCE = [
    ModelEvidence(evidence_id=f"card_{i}#c0", source="github", quote=f"Quote {i}.")
    for i in range(8)
]
PROFILE = {"skills": ["python"], "hours_per_week": 10, "weeks_available": 12, "team_size": 1,
           "compute": "laptop", "goal": "portfolio", "interests": []}  # fmt: skip


def dev_bundle() -> list[dict[str, Any]]:
    """One idea with two asked dimensions and the same evidence, like the real bundle."""
    rows = []
    for dim in (Dimension.DEMAND_PAIN, Dimension.RISK):
        req = request(dimension=dim)
        rows.append({"probe": "dev_x", "request_key": request_key(req),
                     "request": req.model_dump(mode="json")})  # fmt: skip
    return rows


def dev_row(reviewer: str, **over: str) -> dict[str, str]:
    """A filled idea row. Dimensions that were not asked carry the n/a marker."""
    row = dict.fromkeys(REVIEWER_COLUMNS, "") | {d: NOT_ASKED for d in DIMENSIONS}
    filled = {"idea_id": "dev_x", "reviewer": reviewer, "labelled_blind": "yes",
              "demand_pain": "3", "risk": "4"}  # fmt: skip
    return row | filled | over


def keys() -> dict[str, str]:
    return {str(b["request"]["dimension"]): str(b["request_key"]) for b in dev_bundle()}


def test_dev_sheet_has_one_row_per_idea_and_never_shows_a_model_output_or_label() -> None:
    rows = dev_sheet_rows(dev_bundle())
    assert len(rows) == 1 and rows[0]["idea_id"] == "dev_x"
    assert rows[0]["demand_pain"] == rows[0]["risk"] == "" and rows[0]["feasibility"] == NOT_ASKED
    assert all(rows[0][c] == "" for c in ("reviewer", "labelled_blind", "opt_note"))
    assert not any("draft" in c or "model" in c or "predict" in c for c in rows[0])
    text = brief(dev_bundle())
    assert "[card_a#c0] (github) Flashcards app for exams." in text
    assert text.count("Flashcards app for exams.") == 1  # evidence is read once, not per dimension
    assert "### demand_pain" in text and "### risk" in text and "anchor 3" in text


def test_dev_labels_agree_within_half_a_point_or_need_reconciliation() -> None:
    bundle, k = dev_bundle(), keys()
    close, errors = combine(bundle, [[dev_row("momin")], [dev_row("rafay", demand_pain="3.5")]])
    assert not errors
    by_dim = {r["dimension"]: r for r in close["rows"]}
    assert (
        by_dim["demand_pain"]["status"] == "agreed"
        and by_dim["demand_pain"]["target"]["score"] == 3.25
    )
    assert by_dim["risk"]["request_key"] == k["risk"] and by_dim["risk"]["target"]["score"] == 4.0
    far, _ = combine(bundle, [[dev_row("momin")], [dev_row("rafay", demand_pain="4.5")]])
    row = next(r for r in far["rows"] if r["dimension"] == "demand_pain")
    assert row["status"] == "needs_reconciliation" and row["target"] is None
    assert far["agreement"]["score_mae_between_reviewers"] == 0.75  # (1.5 + 0.0) / 2
    fixed, errors = combine(
        bundle,
        [[dev_row("momin")], [dev_row("rafay", demand_pain="4.5")]],
        [dev_row("momin+rafay", demand_pain="4")],
    )
    row = next(r for r in fixed["rows"] if r["dimension"] == "demand_pain")
    assert not errors and row["target"] == {
        "abstain": False, "score": 4.0, "status": "reconciled", "reviewers": ["momin+rafay"],
        "blind": True,
    }  # fmt: skip


def test_non_blind_reviewed_labels_are_accepted_but_never_counted_as_reliability() -> None:
    bundle = dev_bundle()
    same = [[dev_row("momin", labelled_blind="no")], [dev_row("rafay", labelled_blind="no")]]
    done, errors = combine(bundle, same)
    assert not errors
    assert done["grade"] == "provisional_human_reviewed_development_reference"
    target = next(r for r in done["rows"] if r["dimension"] == "risk")["target"]
    assert target["blind"] is False and target["status"] == "agreed" and target["score"] == 4.0
    agreement = done["agreement"]
    assert agreement["independent"] is False and agreement["reliability"] is None
    assert "abstain_agreement" not in agreement  # only under concordance_not_reliability
    assert agreement["concordance_not_reliability"]["score_within_1"] == 1.0
    # One blind and one non-blind label is still not independent evidence.
    mixed, _ = combine(bundle, [[dev_row("momin")], [dev_row("rafay", labelled_blind="no")]])
    assert mixed["agreement"]["independent"] is False
    blind, _ = combine(bundle, [[dev_row("momin")], [dev_row("rafay")]])
    assert blind["grade"] == "blind_human_development_reference"
    assert (
        blind["agreement"]["independent"] is True and blind["agreement"]["abstain_agreement"] == 1.0
    )
    # Everything else is still checked for a non-blind sheet.
    _, errors = combine(bundle, [[dev_row("momin", labelled_blind="no", demand_pain="3.3")]])
    assert len(errors) == 1 and "steps of 0.5" in errors[0]
    _, errors = combine(bundle, [[dev_row("momin", labelled_blind="maybe")]])
    assert len(errors) == 1 and "yes or no" in errors[0]
    _, errors = combine(bundle, [[dev_row("momin", idea_text="A different idea.")]])
    assert len(errors) == 1 and "differs from the bundle" in errors[0]


def test_dev_labels_accept_abstain_and_reject_invalid_cells() -> None:
    bundle = dev_bundle()
    done, errors = combine(bundle, [[dev_row("momin", risk="Abstain")]])
    assert not errors
    risk = next(r for r in done["rows"] if r["dimension"] == "risk")
    assert risk["target"]["abstain"] is True and risk["target"]["score"] is None
    for bad, expected in [
        (dev_row("momin", demand_pain="3.3"), "steps of 0.5"),
        (dev_row("momin", demand_pain=""), "number 0-5"),
        (dev_row("momin", labelled_blind=""), "labelled_blind"),
        (dev_row("momin", feasibility="2"), "not asked"),
        (dev_row("momin", opt_evidence_situation="great"), "opt_evidence_situation"),
        (dev_row("momin", idea_id="other"), "not in this bundle"),
    ]:
        _, errors = combine(bundle, [[bad]])
        assert len(errors) == 1 and expected in errors[0], (expected, errors)
    _, errors = combine(bundle, [[dev_row("momin"), dev_row("momin")]])
    assert any("labelled it twice" in e for e in errors)
    _, errors = combine(bundle, [[dev_row("momin")]], [dev_row("momin")])
    assert any("signed by both handles" in e for e in errors)
    empty, errors = combine(bundle, [[dev_row("")]])
    assert not errors and {r["status"] for r in empty["rows"]} == {"unlabelled"}


def test_dev_sheet_refuses_an_idea_whose_dimensions_saw_different_evidence() -> None:
    other = request(dimension=Dimension.RISK, evidence=EIGHT_EVIDENCE)
    mixed = [dev_bundle()[0], {"probe": "dev_x", "request_key": request_key(other),
                               "request": other.model_dump(mode="json")}]  # fmt: skip
    with pytest.raises(ValueError, match="differ in evidence"):
        dev_sheet_rows(mixed)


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
    """A row with only the four compulsory judgment fields (plus the case id) filled."""
    row = dict.fromkeys(GOLDEN_REVIEWER_COLUMNS, "") | {
        "case_id": case_id, "reviewer": reviewer, "labelled_blind": "yes",
        "expected_verdict": verdict, "reasoning": "synthetic test row",
    }  # fmt: skip
    return row | over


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
        golden_row("g2", "momin", "NO-GO", opt_risk_blocker="fraud", opt_score_risk="0.5"),
    ]
    rafay = [
        golden_row("g1", "rafay", "PIVOT"),
        golden_row("g2", "rafay", "NO-GO", opt_risk_blocker="forgery"),
    ]
    result, errors, _ = merge(golden, [momin, rafay])
    assert not errors
    by_id = {c["case_id"]: c for c in result["cases"]}
    assert by_id["g1"]["status"] == "needs_reconciliation" and len(by_id["g1"]["labels"]) == 2
    assert by_id["g2"]["status"] == "agreed" and by_id["g2"]["reconciled_decision"] == "NO-GO"
    # Optional fields are kept when given and are simply empty otherwise.
    assert by_id["g2"]["labels"][0]["optional"]["scores"]["risk"] == 0.5
    assert by_id["g1"]["labels"][0]["optional"]["scores"]["risk"] is None
    settled, errors, _ = merge(
        golden,
        [[golden_row("g1", "momin", "GO")], [golden_row("g1", "rafay", "PIVOT")]],
        [golden_row("g1", "momin+rafay", "PIVOT", reconciliation_note="competition is strong")],
    )
    assert not errors and settled["cases"][0]["reconciled_decision"] == "PIVOT"
    assert [x["verdict"] for x in settled["cases"][0]["labels"]] == ["GO", "PIVOT"]


def test_golden_sheet_order_does_not_follow_the_plan_order() -> None:
    topics = (
        "beekeeping hives",
        "tram timetables",
        "chess openings",
        "bakery stock",
        "birdsong",
        "kayak rentals",
        "tax forms",
        "seed libraries",
        "bus fares",
        "poetry slams",
        "bike repair",
        "glacier surveys",
        "tea blending",
        "sign language",
        "fish markets",
        "quilt patterns",
        "comet tracking",
        "tool lending",
        "orchard picking",
        "lighthouse logs",
        "cave mapping",
        "pottery glazes",
        "stamp trading",
        "wind turbines",
    )
    rows = plan_rows()
    for row, topic in zip(rows, topics, strict=True):
        row |= {"idea_text": f"A helper for {topic}", "skills": "python", "hours_per_week": "8",
                "weeks_available": "10", "team_size": "1", "compute": "laptop",
                "goal": "portfolio", "source": "test"}  # fmt: skip
    data, errors, _ = cases_from_slots(rows)
    assert not errors
    golden = GoldenCases.model_validate(data)
    ids = [r["case_id"] for r in sheet_rows(golden, {})]
    assert sorted(ids) == [r["case_id"] for r in plan_rows()] and ids != sorted(ids)
    assert ids == [r["case_id"] for r in sheet_rows(golden, {})]  # fixed, not random per run


def test_golden_merge_refuses_bad_compulsory_fields_and_warns_on_gates() -> None:
    golden = GoldenCases.model_validate(cases())
    _, errors, warnings = merge(
        golden,
        [[golden_row("g1", "momin", "GO", labelled_blind=""),
          golden_row("g2", "momin", "MAYBE"),
          golden_row("g1", "momin+rafay", "GO"),
          golden_row("g2", "rafay", "NO-GO", reasoning=""),
          golden_row("g1", "rafay", "GO", opt_score_risk="9"),
          golden_row("g2", "rafay", "GO", opt_risk_blocker="forgery")]],
    )  # fmt: skip
    assert len(errors) == 5 and any("GO although a hard gate" in w for w in warnings)
    assert any("must be GO, PIVOT, NO-GO or INSUFFICIENT_EVIDENCE" in e for e in errors)
    assert any("joint label belongs" in e for e in errors)


def test_golden_non_blind_labels_merge_but_are_not_reported_as_reliability() -> None:
    golden = GoldenCases.model_validate(cases())
    momin = [
        golden_row("g1", "momin", "GO", labelled_blind="no"),
        golden_row("g2", "momin", "NO-GO"),
    ]
    rafay = [golden_row("g1", "rafay", "PIVOT"), golden_row("g2", "rafay", "NO-GO")]
    joint = golden_row(
        "g1", "momin+rafay", "GO", reconciliation_note="n", human_override="yes",
        approval_provenance="chat",
    )  # fmt: skip
    result, errors, _ = merge(golden, [momin, rafay], [joint])
    agreement = result["agreement"]
    assert not errors and agreement["independent"] is False and agreement["reliability"] is None
    assert agreement["concordance_not_reliability"]["verdict_agreement"] == 0.5
    assert agreement["agreement_with_reconciled"] == {"momin": 2, "rafay": 1}
    first = result["cases"][0]
    assert (
        first["labels"][0]["blind"] is False and first["reconciliation"]["human_override"] == "yes"
    )
    independent, _, _ = merge(
        golden, [[golden_row("g1", "momin", "GO")], [golden_row("g1", "rafay", "GO")]]
    )
    assert independent["agreement"]["independent"] is True


def test_the_golden_plan_is_24_cases_with_balanced_splits_and_all_four_gates() -> None:
    plan = plan_rows()
    assert len(plan) == 24 and len({r["case_id"] for r in plan}) == 24
    for split in ("tuning", "holdout"):
        rows = [r for r in plan if r["split"] == split]
        assert len(rows) == 12
        verdicts = Counter(r["intended_verdict"] for r in rows)
        assert verdicts == {"GO": 3, "PIVOT": 3, "NO-GO": 4, "INSUFFICIENT_EVIDENCE": 2}
        assert sum(r["kind"] == "borderline" for r in rows) == 2
        text = " ".join(r["must_exercise"] for r in rows)
        for gate in ("EVIDENCE gate", "FEASIBILITY gate", "RISK gate", "DUPLICATE gate"):
            assert text.count(gate) == 1
        assert Counter(r["author"] for r in rows) == {"momin": 6, "rafay": 6}
    assert all(r["idea_text"] == "" and r["source"] == "" for r in plan)  # nothing pre-written


def test_the_committed_slot_sheet_is_the_blank_plan() -> None:
    text = (ROOT / "eval/golden/case-slots.csv").read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    assert rows == plan_rows()


def test_filled_slots_become_validated_cases_and_empty_slots_are_reported() -> None:
    rows = plan_rows()
    rows[0] |= {"idea_text": "A recipe planner for hostel students on tight budgets.",
                "skills": "python; sql", "hours_per_week": "10", "weeks_available": "12",
                "team_size": "2", "compute": "laptop", "goal": "portfolio",
                "interests": "food", "source": "written by momin", "variants": ""}  # fmt: skip
    data, errors, unfilled = cases_from_slots(rows)
    assert not errors and len(data["cases"]) == 1 and len(unfilled) == 23
    assert data["cases"][0]["profile"]["skills"] == ["python", "sql"]
    GoldenCases.model_validate(data)
    for broken, expected in [
        ({"source": ""}, "source"),
        ({"compute": "supercomputer"}, "compute"),
        ({"hours_per_week": "many"}, "could not convert"),
    ]:
        rows[0] |= broken
        _, errors, _ = cases_from_slots(rows)
        assert len(errors) == 1 and expected in errors[0], errors
        rows[0] |= {"source": "written by momin", "compute": "laptop", "hours_per_week": "10"}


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


def test_slot_progress_and_evidence_summary_report_counts_only() -> None:
    rows = plan_rows()
    rows[0]["idea_text"] = "A written idea."
    progress = slot_progress(rows)
    assert progress["momin"]["filled"] == ["g01"] and len(progress["momin"]["empty"]) == 11
    assert len(progress["rafay"]["empty"]) == 12 and not progress["rafay"]["filled"]
    pack = {
        "g02": [{"evidence_id": "a", "source": "github", "quote": "Q one.", "url": "https://x/1"}],
        "g01": [
            {"evidence_id": "b", "source": "devto", "quote": "Q two.", "url": "https://x/2"},
            {"evidence_id": "c", "source": "github", "quote": "Q three.", "url": "https://x/2"},
        ],
    }
    summary = evidence_summary(pack)
    assert list(summary) == ["g01", "g02"]
    assert summary["g01"] == {
        "items": 2, "independent_sources": 2, "platforms": ["devto", "github"],
        "distinct_urls": 1, "evidence_gate": "fail",
    }  # fmt: skip
    assert summary["g02"]["evidence_gate"] == "fail" and summary["g02"]["independent_sources"] == 1
    assert "Q one" not in str(summary)  # no third-party text leaves the pack


def test_the_frozen_golden_cases_follow_the_plan_and_keep_their_provenance() -> None:
    cases = GoldenCases.model_validate_json((ROOT / "eval/golden/cases.json").read_bytes())
    plan = {r["case_id"]: r for r in plan_rows()}
    assert [c.case_id for c in cases.cases] == list(plan) and len(cases.cases) == 24
    for case in cases.cases:
        assert (case.kind, case.split) == (plan[case.case_id]["kind"], plan[case.case_id]["split"])
        assert "AI-drafted by ChatGPT" in case.source and "review pending" in case.source
    assert Counter(c.split for c in cases.cases) == {"tuning": 12, "holdout": 12}
