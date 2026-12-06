# ruff: noqa: E501
"""M10t review: balanced sample, reviewer split, independent-first flow, import. Synthetic data."""

import json
from pathlib import Path
from typing import Any

import pytest

from scripts.m10t_dataset import dump
from scripts.m10t_review import DIMENSIONS, Review, assign, display, import_reviews, select
from shared.schemas.training import TrainingExample
from shared.schemas.verdict import Dimension
from tests.test_m10t_dataset import TEACHER
from tests.test_model_service import GOOD, RUBRIC, request


def make(n: int, dimension: str, **target: Any) -> TrainingExample:
    rubric = RUBRIC.model_copy(update={"dimension": Dimension(dimension)})
    return TrainingExample.model_validate(
        {
            "example_id": f"ex_{n}", "idea_id": f"idea_{n}",
            "request": request(
                idea_text=f"Idea number {n}", dimension=Dimension(dimension), agent=dimension, rubric=rubric
            ),
            "target": GOOD | target, "origin": "teacher_draft",
            "teacher": TEACHER | {"model": f"teacher-{n % 3}"}, "split": "dev" if n % 4 == 0 else "train",
        }
    )  # fmt: skip


@pytest.fixture
def pool() -> list[TrainingExample]:
    return [
        make(i * 6 + d, name, score=float(i % 6))
        for i in range(12)
        for d, name in enumerate(DIMENSIONS)
    ]


def test_sample_is_ten_per_dimension_split_evenly_between_two_reviewers(
    pool: list[TrainingExample],
) -> None:
    chosen, balance = select(pool, seed=5, heldout=10)
    assert len(chosen) == 60 and len({e.example_id for e in chosen}) == 60
    shares = assign(chosen)
    assert {len(v) for v in shares.values()} == {30}
    assert not {e.example_id for e in shares["momin"]} & {e.example_id for e in shares["rafay"]}
    for share in shares.values():
        per = [sum(1 for e in share if e.request.dimension.value == d) for d in DIMENSIONS]
        assert per == [5] * 6
    assert sum(1 for e in chosen if e.split == "dev") >= 10 and balance["ideas"] == 60
    assert select(pool, seed=5, heldout=10)[0] == chosen  # deterministic


def test_what_the_reviewer_sees_never_holds_the_teacher_judgment(
    pool: list[TrainingExample],
) -> None:
    shown = json.dumps(display(pool[0], {}))
    assert str(GOOD["reason"]) not in shown and "teacher-" not in shown


def test_review_flow_requires_own_judgment_first_and_imports_into_the_pipeline(
    pool: list[TrainingExample], tmp_path: Path
) -> None:
    chosen, _ = select(pool, seed=5, heldout=10)
    shares = assign(chosen)
    (tmp_path / "split.jsonl").write_text(dump(pool), encoding="utf-8")
    for name, share in shares.items():
        rows = [display(e, {}) for e in share]
        (tmp_path / f"assignment-{name}.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
        )
    review = Review(tmp_path, "momin")
    first, second = (e.example_id for e in shares["momin"][:2])
    with pytest.raises(ValueError, match="own judgment first"):
        review.decide({"example_id": first, "decision": "accepted"})
    shown = review.reveal(
        {"example_id": first, "abstain": False, "score": "2", "confidence": "0.5", "note": ""}
    )
    assert shown["score"] == next(e.target.score for e in shares["momin"] if e.example_id == first)
    assert shown["reason"] == GOOD["reason"]
    review.decide({"example_id": first, "decision": "accepted", "note": "fine"})
    review.reveal(
        {"example_id": second, "abstain": False, "score": "1", "confidence": "", "note": ""}
    )
    with pytest.raises(ValueError):  # a correction must still cite supplied evidence
        review.decide(
            {"example_id": second, "decision": "corrected", "corrected_abstain": False,
             "corrected_score": "1", "corrected_confidence": "0.5",
             "corrected_evidence_ids": "card_a#c0", "corrected_reason": ""}
        )  # fmt: skip
    review.decide(
        {"example_id": second, "decision": "corrected", "corrected_abstain": False,
         "corrected_score": "1", "corrected_confidence": "0.5",
         "corrected_evidence_ids": "card_a#c0", "corrected_reason": "card_a#c0 is weak."}
    )  # fmt: skip
    assert [i["done"] for i in review.status()[:3]] == ["accepted", "corrected", ""]
    out = tmp_path / "out" / "checked.jsonl"
    out.parent.mkdir()
    import_reviews(type("A", (), {"dir": tmp_path, "out": out})())
    done = {
        e.example_id: e
        for e in (
            TrainingExample.model_validate_json(x) for x in out.read_text("utf-8").splitlines()
        )
    }
    check = done[first].human_check
    assert check is not None and check.reviewer == "momin"
    assert done[second].target.score == 1.0 and done[second].origin == "human_checked"
    assert sum(1 for e in done.values() if e.human_check) == 2  # nothing else was approved


def test_ai_suggestions_appear_only_after_the_reviewers_own_judgment_and_never_count(
    pool: list[TrainingExample], tmp_path: Path
) -> None:
    chosen, _ = select(pool, seed=5, heldout=10)
    shares = assign(chosen)
    (tmp_path / "split.jsonl").write_text(dump(pool), encoding="utf-8")
    first = shares["rafay"][0].example_id
    for name, share in shares.items():
        (tmp_path / f"assignment-{name}.jsonl").write_text(
            "".join(json.dumps(display(e, {})) + "\n" for e in share), encoding="utf-8"
        )
    suggestion = {"example_id": first, "recommendation": "Reject", "counts_as_human_review": False}
    (tmp_path / "ai-suggestions.json").write_text(
        json.dumps({"suggestions": [suggestion]}), encoding="utf-8"
    )
    review = Review(tmp_path, "rafay", ai=True)
    assert "Reject" not in json.dumps(review.status())  # nothing before the own judgment
    shown = review.reveal(
        {"example_id": first, "abstain": False, "score": "2", "confidence": "", "note": ""}
    )
    assert shown["ai"]["recommendation"] == "Reject"
    review.decide({"example_id": first, "decision": "accepted"})
    log = [json.loads(x) for x in (tmp_path / "review-rafay.jsonl").read_text("utf-8").splitlines()]
    assert log[-1]["decision"] == "accepted" and log[-1]["ai_shown"] is True  # human decides
    assert Review(tmp_path, "rafay").ai == {}  # off unless asked for
