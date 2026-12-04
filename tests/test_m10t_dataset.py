"""M10t dataset tooling: provenance rules, idea-level split, golden exclusion, export, review."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from scripts.m10t_dataset import (
    REVIEWER_COLUMNS,
    apply_review,
    assign_splits,
    assistant_text,
    check_targets,
    coverage,
    export,
    fingerprint,
    main,
    review_rows,
)
from services.model.prompt import SYSTEM_RULES
from shared.inference_checks import parse_output
from shared.schemas.training import TrainingExample
from tests.test_model_service import GOOD, request

NOW = datetime(2026, 12, 4, tzinfo=UTC)
TEACHER = {"provider": "hosted", "model": "teacher-x", "prompt_version": "m10-prompt@v2",
           "generated_at": NOW}  # fmt: skip


def example(n: int, idea: str | None = None, **over: Any) -> TrainingExample:
    text = idea or f"Idea number {n} for students"
    data: dict[str, Any] = {
        "example_id": f"ex_{n}",
        "idea_id": f"idea_{n}",
        "request": request(idea_text=text),
        "target": GOOD,
        "origin": "teacher_draft",
        "teacher": TEACHER,
    } | over
    return TrainingExample.model_validate(data)


def test_provenance_cannot_claim_a_human_check_that_did_not_happen() -> None:
    with pytest.raises(ValidationError, match="human_checked needs"):
        example(1, origin="human_checked")
    with pytest.raises(ValidationError, match="must name its teacher"):
        example(1, teacher=None)
    check = {"reviewer": "momin", "checked_at": NOW, "decision": "accepted"}
    with pytest.raises(ValidationError, match="must have origin human_checked"):
        example(1, human_check=check)
    assert example(1, origin="human_checked", human_check=check).origin == "human_checked"


def test_targets_must_pass_the_m10_output_checks() -> None:
    with pytest.raises(ValidationError, match="fails the M10 output checks"):
        example(1, target=GOOD | {"evidence_ids": ["card_zzz#c0"]})


def test_split_is_by_idea_text_and_excludes_the_golden_set() -> None:
    examples = [example(n) for n in range(200)]
    # The same idea text under another id must land in the same split.
    examples.append(example(999, idea="Idea number 7 for STUDENTS "))
    golden_text = "Idea number 3 for students"
    # These synthetic texts differ only by a number, so the lexical variant check (tested in
    # test_human_labels) would treat them all as variants; threshold 1.0 keeps exact matching.
    kept, excluded = assign_splits(examples, 0.2, {"idea_5"}, {golden_text}, threshold=1.0)
    assert excluded == 2
    ids = {e.idea_id for e in kept}
    assert "idea_5" not in ids and "idea_3" not in ids
    split_of = {e.idea_id: e.split for e in kept}
    assert split_of["idea_7"] == split_of["idea_999"]
    dev = sum(1 for e in kept if e.split == "dev")
    assert 20 < dev < 60  # roughly 20 percent, deterministic
    again, _ = assign_splits(examples, 0.2, {"idea_5"}, {golden_text}, threshold=1.0)
    assert [e.split for e in again] == [e.split for e in kept]


def test_fingerprint_ignores_case_accents_and_spacing() -> None:
    assert fingerprint("Café  app ") == fingerprint("cafe app")


def test_export_uses_the_serving_prompt_and_a_parseable_target() -> None:
    kept, _ = assign_splits([example(n) for n in range(30)], 0.2, set(), set())
    records = export(kept, "train", {"teacher_draft"})
    assert records and all(r["messages"][0]["content"].startswith(SYSTEM_RULES) for r in records)
    content = records[0]["messages"][-1]["content"]
    assert list(json.loads(content))[:3] == ["evidence_ids", "reason", "abstain"]
    parsed = parse_output(content)
    assert parsed.judgment is not None and not parsed.problems
    with pytest.raises(ValueError, match="run split first"):
        export([example(1)], "train", {"teacher_draft"})


def test_export_drops_unrequested_gate_fields() -> None:
    e = example(1, target=GOOD | {"estimated_build_hours": 40})
    assert "estimated_build_hours" not in json.loads(assistant_text(e))


def test_review_sheet_is_stratified_and_never_prefilled() -> None:
    examples = [example(n) for n in range(10)]
    rows = review_rows(examples, 4, seed=1)
    assert len(rows) == 4
    assert all(row[column] == "" for row in rows for column in REVIEWER_COLUMNS)


def test_apply_review_records_only_filled_rows() -> None:
    examples = [example(1), example(2), example(3), example(4)]
    blank = dict.fromkeys(REVIEWER_COLUMNS, "")
    rows = [
        {"example_id": "ex_1"} | blank,
        {"example_id": "ex_2"} | blank | {"reviewer": "momin", "decision": "accepted"},
        {"example_id": "ex_3"} | blank | {"reviewer": "rafay", "decision": "rejected"},
        {"example_id": "ex_4"} | blank | {
            "reviewer": "momin", "decision": "corrected", "corrected_abstain": "false",
            "corrected_score": "2", "corrected_confidence": "0.5",
            "corrected_evidence_ids": "card_b#c0", "corrected_reason": "card_b#c0 is thin.",
        },
    ]  # fmt: skip
    updated, outcome = apply_review(examples, rows, NOW)
    assert outcome == {"left_unreviewed": 1, "accepted": 1, "rejected": 1, "corrected": 1}
    by_id = {e.example_id: e for e in updated}
    assert by_id["ex_1"].origin == "teacher_draft" and by_id["ex_1"].human_check is None
    assert by_id["ex_2"].origin == "human_checked"
    assert not by_id["ex_3"].usable
    assert by_id["ex_4"].target.score == 2 and by_id["ex_4"].human_check is not None
    stats = coverage(updated)
    assert stats["human_checked_or_written"] == 2 and stats["rejected_by_reviewer"] == 1


def test_apply_review_rejects_a_correction_that_cites_unsupplied_evidence() -> None:
    blank = dict.fromkeys(REVIEWER_COLUMNS, "")
    row = {"example_id": "ex_1"} | blank | {
        "reviewer": "momin", "decision": "corrected", "corrected_abstain": "false",
        "corrected_score": "2", "corrected_confidence": "0.5",
        "corrected_evidence_ids": "card_fake#c0", "corrected_reason": "card_fake#c0",
    }  # fmt: skip
    with pytest.raises(ValidationError):
        apply_review([example(1)], [row], NOW)


def test_cli_refuses_to_write_inside_the_repository(tmp_path: Path) -> None:
    source = tmp_path / "examples.jsonl"
    source.write_text(example(1).model_dump_json() + "\n", encoding="utf-8")
    inside = Path(__file__).resolve().parents[1] / "eval" / "results" / "train.jsonl"
    with pytest.raises(SystemExit, match="outside Git"):
        main(["split", str(source), "--no-golden-set-yet", "--out", str(inside)])
    with pytest.raises(SystemExit, match="--golden"):
        main(["split", str(source), "--out", str(tmp_path / "split.jsonl")])
    main(["split", str(source), "--no-golden-set-yet", "--out", str(tmp_path / "split.jsonl")])
    assert (tmp_path / "split.jsonl").exists()


def test_coverage_counts_situations_and_flags_reworded_duplicate_ideas() -> None:
    original = "A flashcard app that turns lecture slides into spaced-repetition quizzes."
    reworded = "An app turning lecture slides into spaced repetition flashcard quizzes"
    items = [
        example(1, idea=original, situations=["weak_evidence", "conflicting_evidence"]),
        example(2, idea=reworded, situations=["weak_evidence"]),
        example(3, idea="A canteen pre-ordering system for campus lunch queues"),
    ]
    cov = coverage(items)
    assert cov["by_situation"] == {"weak_evidence": 2, "conflicting_evidence": 1}
    pairs = cov["near_duplicate_idea_pairs"]
    assert len(pairs) == 1 and {pairs[0]["idea_a"], pairs[0]["idea_b"]} == {"idea_1", "idea_2"}
    assert cov["ideas"] == 3  # not 2: the checker reports the padding, it does not hide it
    with pytest.raises(ValidationError):
        example(4, situations=["made_up"])


def test_targets_report_every_unmet_requirement_and_pass_only_when_all_are_met() -> None:
    small = check_targets(coverage([example(n) for n in range(5)]))
    unmet = {c["check"] for c in small if not c["met"]}
    assert {"usable examples", "distinct ideas", "human-checked or written"} <= unmet
    assert "risk score band 3.5-5" in {c["check"] for c in small}
    dims = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")
    full = {
        "usable": 420, "ideas": 70, "near_duplicate_idea_pairs": [], "human_checked_or_written": 60,
        "by_score_band": {"abstain": 45}, "by_dimension": dict.fromkeys(dims, 70),
        "score_bands_by_dimension": {d: {"0-1.5": 20, "2-3": 25, "3.5-5": 25} for d in dims},
        "by_situation": {"conflicting_evidence": 15, "weak_evidence": 30, "no_evidence": 10,
                         "poisoned_evidence": 5},
        "gate_positives": {"legal_or_safety_blocker": 10, "duplicate_product": 10},
    }  # fmt: skip
    assert all(c["met"] for c in check_targets(full))
    assert not all(c["met"] for c in check_targets(full | {"near_duplicate_idea_pairs": [{}]}))
