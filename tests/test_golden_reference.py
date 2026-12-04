"""The approved golden reference verdicts (Task B): what is committed and how it is protected.

The committed labels hold two non-blind human labels per case plus the approved joint verdict.
These tests read them; they never create a label.
"""

import json
from collections import Counter
from pathlib import Path

from scripts.golden_set import GoldenCases, score_check
from scripts.m10t_dataset import assign_splits, protected_ideas
from tests.test_m10t_dataset import example

ROOT = Path(__file__).resolve().parents[1]
LABELS = json.loads((ROOT / "eval/golden/labels.json").read_text(encoding="utf-8"))
CASES = GoldenCases.model_validate_json((ROOT / "eval/golden/cases.json").read_bytes())


def test_every_case_has_two_original_labels_and_one_approved_reconciliation() -> None:
    assert [c["case_id"] for c in LABELS["cases"]] == [c.case_id for c in CASES.cases]
    for case in LABELS["cases"]:
        assert case["status"] == "reconciled" and case["reconciled_decision"]
        assert sorted(x["reviewer"] for x in case["labels"]) == ["momin", "rafay"]
        assert all(x["blind"] is False for x in case["labels"])
        assert case["reconciliation"]["reconciled_by"] == ["momin", "rafay"]
        assert "Reviews not independent" in case["reconciliation"]["approval_provenance"]
    # The split and kind are those of the frozen cases, not re-derived.
    for case, frozen in zip(LABELS["cases"], CASES.cases, strict=True):
        assert (case["split"], case["kind"]) == (frozen.split, frozen.kind)


def test_agreement_is_reported_as_concordance_and_never_as_reliability() -> None:
    agreement = LABELS["agreement"]
    assert agreement["independent"] is False and agreement["reliability"] is None
    assert agreement["concordance_not_reliability"] == {
        "double_labelled": 24,
        "verdict_agreement": 0.667,
        "verdict_kappa": 0.534,
    }
    assert agreement["agreement_with_reconciled"] == {"momin": 18, "rafay": 22}
    assert agreement["reconciled_verdicts"] == {
        "GO": 6,
        "PIVOT": 4,
        "NO-GO": 10,
        "INSUFFICIENT_EVIDENCE": 4,
    }


def test_g02_and_g14_are_recorded_as_human_judgment_overrides() -> None:
    flagged = {c["case_id"] for c in LABELS["cases"] if c["reconciliation"].get("human_override")}
    assert flagged == {"g02", "g14"}
    checked = {r["case_id"]: r for r in score_check(LABELS, "rafay")}
    for case_id, weighted in (("g02", 69.0), ("g14", 67.5)):
        row = checked[case_id]
        assert row["weighted_score"] == weighted < 70 and row["score_implied_verdict"] == "PIVOT"
        assert row["reconciled_decision"] == "GO"
    # Every verdict that differs from its score-implied one is either an override or gate-settled.
    gate_settled = {"g09", "g21"}
    assert {k for k, r in checked.items() if not r["matches"]} == flagged | gate_settled


def test_the_weighted_scores_are_recomputed_from_the_recorded_dimension_scores() -> None:
    rows = {r["case_id"]: r for r in score_check(LABELS, "rafay")}
    assert len(rows) == 22  # the two thin-evidence cases with no evidence carry no scores
    assert rows["g06"]["weighted_score"] == 49.5 and rows["g18"]["weighted_score"] == 48.0
    assert rows["g02"]["weighted_score"] == 69.0


def test_no_golden_case_can_enter_the_fine_tuning_split() -> None:
    exclusion = {
        "idea_ids": [c.case_id for c in CASES.cases],
        "idea_texts": [t for c in CASES.cases for t in (c.idea_text, *c.variants)],
    }
    ids, texts = protected_ideas(exclusion)
    golden = [example(n, idea=c.idea_text) for n, c in enumerate(CASES.cases)]
    other = [example(100 + n) for n in range(50)]
    kept, excluded = assign_splits([*golden, *other], 0.2, ids, texts, threshold=0.5)
    assert excluded >= len(golden)
    assert not {e.request.idea_text for e in kept} & {c.idea_text for c in CASES.cases}
    assert Counter(e.split for e in kept)  # the unrelated ideas still land in splits
