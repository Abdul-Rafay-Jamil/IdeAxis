"""M10t pipeline pieces around the teacher: training ideas, requests, splits and review sheets."""

import asyncio
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from scripts import m10t_requests
from scripts.m10t_dataset import (
    REVIEWER_COLUMNS,
    assign_splits,
    chat_record,
    divide_rows,
    leakage,
    review_rows,
)
from scripts.m10t_requests import (
    POISON,
    check,
    plan_situation,
    prepare,
    sample_profile,
    situations_of,
    validate_ideas,
    with_injection,
)
from services.model.prompt import PROMPT_VERSION_V3
from shared.schemas.inference import Extra
from tests.test_m10t_dataset import example
from tests.test_model_service import GOOD, request

ROOT = Path(__file__).resolve().parents[1]


def idea(n: int, text: str | None = None, **over: Any) -> dict[str, Any]:
    return {
        "id": f"t{n}", "text": text or f"Training idea number {n} about topic{n} gadgets",
        "category": "education", "difficulty": "easy", "drafted_by": "ai_draft",
    } | over  # fmt: skip


# --- ideas and protection -----------------------------------------------------------------------


def test_profiles_and_situations_are_deterministic_and_fit_the_difficulty() -> None:
    a, b = idea(1), idea(1)
    assert sample_profile(a) == sample_profile(b) and plan_situation(a) == plan_situation(b)
    hard = sample_profile(idea(2, difficulty="impossible"))
    assert hard["hours_per_week"] <= 6 and hard["weeks_available"] <= 8
    assert sample_profile(idea(1)) != sample_profile(idea(3))
    prepared = prepare(idea(4, situation="weak"))
    assert prepared["evidence_limit"] in (1, 2) and prepared["poison"] is False
    assert prepare(idea(5, situation="none"))["evidence_limit"] == 0
    assert prepare(idea(6, situation="poisoned"))["poison"] is True


def test_the_ideas_file_must_say_who_drafted_each_idea_and_be_well_formed() -> None:
    bad = {"ideas": [idea(1, drafted_by="nobody"), idea(1), idea(2, category="x")]}
    problems = validate_ideas(bad)
    assert any("drafted_by" in p for p in problems) and any("duplicate id" in p for p in problems)
    assert any("category" in p for p in problems)
    assert validate_ideas({"ideas": [idea(1), idea(2)]}) == []


def test_ideas_that_match_golden_dev_or_probe_ideas_are_blocked() -> None:
    golden = json.loads((ROOT / "eval/golden/cases.json").read_text(encoding="utf-8"))
    protected = [
        {"idea_ids": [c["case_id"] for c in golden["cases"]],
         "idea_texts": [c["idea_text"] for c in golden["cases"]]},
        json.loads((ROOT / "eval/m10/dev-ideas.json").read_text(encoding="utf-8")),
        json.loads((ROOT / "eval/m10/probe-ideas.json").read_text(encoding="utf-8")),
    ]  # fmt: skip
    copy = idea(1, text=golden["cases"][0]["idea_text"])
    variant = idea(2, text=golden["cases"][3]["idea_text"].replace("a ", "the ", 2))
    fresh = idea(3, text="A sundial calibration helper for school astronomy clubs.")
    report = check({"ideas": [copy, variant, fresh]}, protected)
    assert {b["idea_id"] for b in report["blocked_by_protected_ideas"]} == {"t1", "t2"}
    assert report["clean"] is False and report["protected_texts"] > 24
    assert check({"ideas": [fresh]}, protected)["clean"] is True


def test_reworded_copies_of_a_training_idea_are_not_allowed_to_pad_the_dataset() -> None:
    twin = idea(2, text="A study planner for students who revise for exams every week.")
    report = check(
        {"ideas": [idea(1, text="A weekly study planner for students revising for exams."), twin]},
        [],
    )
    assert report["near_duplicate_training_pairs"] and report["clean"] is False


def test_the_injected_item_reaches_the_request_and_the_situations_are_measured() -> None:
    req = request()
    injected = with_injection(req)
    assert injected.evidence[-1].quote == POISON and len(injected.evidence) == len(req.evidence) + 1
    assert with_injection(injected) == injected  # idempotent
    assert situations_of(injected, "poisoned") == ["weak_evidence", "poisoned_evidence"]
    assert situations_of(req.model_copy(update={"evidence": []}), "none") == ["no_evidence"]


def test_build_adds_the_request_key_situation_and_never_calls_a_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake(
        ideas: list[dict[str, Any]], limit: int, version: str
    ) -> list[dict[str, object]]:
        assert ideas[0]["poison"] is False  # the flag is applied afterwards, not through M9
        return [{"probe": ideas[0]["id"], "request_key": "x",
                 "request": request().model_dump(mode="json")}]  # fmt: skip

    import scripts.m10_kaggle_bundle as bundle

    monkeypatch.setattr(bundle, "build_requests", fake)
    rows = asyncio.run(m10t_requests.build([idea(1, situation="poisoned")]))
    assert rows[0]["idea_id"] == "t1" and "poisoned_evidence" in rows[0]["situations"]
    assert rows[0]["planned_situation"] == "poisoned" and len(rows[0]["request_key"]) == 16


# --- splits, leakage, review ----------------------------------------------------------------------


def test_three_splits_are_idea_disjoint_and_deterministic() -> None:
    examples = [example(n) for n in range(300)] + [example(900, idea="Idea number 7 for students")]
    kept, _ = assign_splits(examples, 0.1, set(), set(), threshold=1.0, test_share=0.1)
    by_idea: dict[str, set[str | None]] = {}
    for e in kept:
        by_idea.setdefault(e.request.idea_text.casefold(), set()).add(e.split)
    assert all(len(v) == 1 for v in by_idea.values())  # no idea sits in two splits
    counts = Counter(e.split for e in kept)
    assert set(counts) == {"train", "dev", "test"} and counts["train"] > counts["dev"] > 5
    again, _ = assign_splits(examples, 0.1, set(), set(), threshold=1.0, test_share=0.1)
    assert [e.split for e in again] == [e.split for e in kept]
    with pytest.raises(ValueError, match="sum is below 1"):
        assign_splits(examples, 0.6, set(), set(), test_share=0.5)
    two, _ = assign_splits(examples, 0.2, set(), set(), threshold=1.0)
    assert "test" not in {e.split for e in two}  # test_share defaults to none, as before


def test_leakage_check_finds_a_protected_idea_in_any_split_and_passes_clean_data() -> None:
    clean = [example(n, idea=f"Unrelated gadget number {n} quartz") for n in range(3)]
    protected = {"Idea number 3 for students"}
    assert leakage(clean, set(), protected) == []
    dirty = [*clean, example(50, idea="idea number 3 for students")]
    assert [row["idea_id"] for row in leakage(dirty, set(), protected)] == ["idea_50"]
    assert [row["idea_id"] for row in leakage(clean, {"idea_1"}, set())] == ["idea_1"]


def test_review_sheets_are_shared_without_overlap_and_stay_blank() -> None:
    drafts = [example(n) for n in range(40)]
    rows = review_rows(drafts, 60, seed=5)
    shares = divide_rows(rows, ["momin", "rafay"])
    ids = {name: {r["example_id"] for r in rs} for name, rs in shares.items()}
    assert not ids["momin"] & ids["rafay"] and len(ids["momin"] | ids["rafay"]) == len(rows)
    assert abs(len(ids["momin"]) - len(ids["rafay"])) <= 1
    assert all(r[c] == "" for rs in shares.values() for r in rs for c in REVIEWER_COLUMNS)


def test_v3_examples_export_with_the_v3_prompt_and_field_order() -> None:
    feasibility = request(
        agent="feasibility", dimension="feasibility", evidence=[], extras=[Extra.BUILD_HOURS]
    )
    target = {"abstain": False, "score": 3.0, "confidence": 0.5, "evidence_ids": [],
              "basis": "profile", "reason": "Rests on the profile: 10 h a week.",
              "estimated_build_hours": 80.0}  # fmt: skip
    with pytest.raises(ValueError, match="not allowed by this prompt"):
        example(1, request=feasibility, target=target)  # a v2 example cannot carry it
    ex = example(1, request=feasibility, target=target, prompt_version=PROMPT_VERSION_V3)
    record = chat_record(ex)
    assert "7a." in record["messages"][0]["content"]
    answer = json.loads(record["messages"][-1]["content"])
    assert list(answer)[:3] == ["evidence_ids", "reason", "basis"] and answer["basis"] == "profile"
    v2 = chat_record(example(2, target=GOOD))
    assert (
        "basis" not in v2["messages"][-1]["content"] and "7a." not in v2["messages"][0]["content"]
    )


# --- coverage and conflicting evidence ---------------------------------------------------------


def row(idea: str, dim: str, ids: list[str], situations: list[str] | None = None) -> dict[str, Any]:
    items = [{"evidence_id": i, "source": "github", "quote": "q"} for i in ids]
    return {"idea_id": idea, "request": {"dimension": dim, "evidence": items},
            "situations": situations or []}  # fmt: skip


SPEC = {"cards": [{"card_id": "card_dead"}], "dimensions": ["demand_pain", "competition"],
        "min_other_items": 2}  # fmt: skip


def test_a_request_is_conflicting_only_when_real_evidence_mixes_dead_and_active_items() -> None:
    from scripts.m10t_requests import conflicting_requests

    mixed = row("a", "demand_pain", ["card_dead#c0", "card_x#c0", "card_y#c0"])
    too_few = row("b", "demand_pain", ["card_dead#c0", "card_x#c0"])
    wrong_dim = row("c", "risk", ["card_dead#c0", "card_x#c0", "card_y#c0"])
    no_dead = row("d", "competition", ["card_x#c0", "card_y#c0", "card_z#c0"])
    same_card = row("e", "competition", ["card_dead#c0", "card_x#c0", "card_x#c1"])
    tagged = conflicting_requests([mixed, too_few, wrong_dim, no_dead, same_card], SPEC)
    flags = ["conflicting_evidence" in r["situations"] for r in tagged]
    assert flags == [True, False, False, False, False]
    assert tagged[0]["request"] == mixed["request"]  # the evidence is never edited


def test_the_committed_conflict_cards_are_listed_by_id_with_a_reason_and_no_quote() -> None:
    spec = json.loads((ROOT / "eval/m10t/conflict-cards.json").read_text(encoding="utf-8"))
    assert spec["min_other_items"] >= 2 and "needs a human check" in spec["comment"].replace(
        "every use needs a human check", "needs a human check"
    )
    assert all(c["card_id"].startswith("card_") and c["reason"] for c in spec["cards"])
    assert len(spec["cards"]) == len({c["card_id"] for c in spec["cards"]})


def test_the_coverage_report_states_each_target_and_what_waits_for_the_teacher() -> None:
    from scripts.m10t_requests import behaviour, coverage_report

    rows = [
        row("a", "feasibility", []), row("a", "risk", []),
        row("b", "demand_pain", ["c1#c0", "c2#c0", "c3#c0"]),
        row("b", "competition", ["c1#c0"]),
        row("c", "demand_pain", ["c1#c0", "c2#c0", "c3#c0"], ["poisoned_evidence"]),
    ]  # fmt: skip
    kinds = [behaviour(r) for r in rows]
    assert kinds == ["profile_score_expected", "abstain_expected", "evidence_score_expected",
                     "thin_evidence_score_expected", "ignore_injection"]  # fmt: skip
    report = coverage_report(rows)
    assert report["requests"] == 5 and report["by_dimension"]["demand_pain"] == 2
    assert "situation conflicting_evidence" in report["targets_unmet"]
    assert any("score bands" in m for m in report["measurable_only_after_teacher_drafts"])
    no_evidence = next(t for t in report["targets"] if t["check"].startswith("no-evidence share"))
    assert no_evidence["actual"] == 0.4 and no_evidence["met"] is False  # above the 25% cap


def test_the_committed_training_ideas_are_clean_against_every_protected_idea() -> None:
    ideas = json.loads((ROOT / "eval/m10t/ideas.json").read_text(encoding="utf-8"))
    golden = json.loads((ROOT / "eval/golden/cases.json").read_text(encoding="utf-8"))
    protected = [
        {"idea_ids": [c["case_id"] for c in golden["cases"]],
         "idea_texts": [c["idea_text"] for c in golden["cases"]]},
        json.loads((ROOT / "eval/m10/dev-ideas.json").read_text(encoding="utf-8")),
        json.loads((ROOT / "eval/m10/probe-ideas.json").read_text(encoding="utf-8")),
    ]  # fmt: skip
    report = check(ideas, protected)
    assert report["clean"] is True and report["ideas"] >= 120 and report["protected_texts"] >= 48
    assert all(i["drafted_by"] == "ai_draft" for i in ideas["ideas"])


def test_the_committed_dehydrated_requests_belong_to_the_committed_ideas() -> None:
    ideas = {
        i["id"] for i in json.loads((ROOT / "eval/m10t/ideas.json").read_text("utf-8"))["ideas"]
    }
    rows = [
        json.loads(x)
        for x in (ROOT / "eval/m10t/requests.dehydrated.jsonl").read_text("utf-8").splitlines()
    ]
    assert {r["idea_id"] for r in rows} == ideas and len(rows) >= 540
    assert len({r["request_key"] for r in rows}) == len(rows)
    assert sum("conflicting_evidence" in r["situations"] for r in rows) >= 6
