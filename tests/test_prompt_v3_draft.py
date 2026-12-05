"""Prompt v2 stays frozen, the scenarios are well formed, and v2 behaviour is the default.

Nothing here changes behaviour. The scenarios are a specification for review, not model output.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from scripts.m10_benchmark_compare import compare, prompt_versions
from services.model.prompt import PROMPT_VERSION, SYSTEM_RULES
from shared.inference_checks import check_judgment
from shared.schemas.inference import Extra, ModelJudgment
from tests.test_m10_benchmark_compare import row
from tests.test_model_service import request

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = json.loads((ROOT / "eval/m10/prompt-v3-scenarios.json").read_text(encoding="utf-8"))
V2_RULES_SHA256 = "537bc0bedc63841b6fd3b26b8a1593db2610a69a62984e290b6652650ca0645f"


def test_prompt_v2_is_unchanged_and_is_the_default() -> None:
    assert PROMPT_VERSION == "m10-prompt@v2"
    assert hashlib.sha256(SYSTEM_RULES.encode()).hexdigest() == V2_RULES_SHA256


def test_scenarios_cover_each_d1_rule_and_keep_the_guards() -> None:
    items = SCENARIOS["scenarios"]
    assert len({s["id"] for s in items}) == len(items) >= 13
    assert SCENARIOS["status"].startswith("Implemented") and "approved" in SCENARIOS["decision"]
    rules = " ".join(s["rule"] for s in items).lower()
    topics = (
        "score normally", "weak but relevant", "ignore irrelevant", "abstain", "feasibility",
        "legal and safety", "hard gates", "never treat missing",
    )  # fmt: skip
    for topic in topics:
        assert topic in rules
    by_id = {s["id"]: s for s in items}
    assert by_id["s12_fabricated_id_is_still_rejected"]["implemented"] is True
    assert all(s["implemented"] and not s["needs_change"] for s in items)


def _judgment(**over: Any) -> ModelJudgment:
    data: dict[str, Any] = {
        "abstain": False, "score": 3.0, "confidence": 0.5, "evidence_ids": [],
        "reason": "From the profile: 10 hours a week for 12 weeks suits a small build.",
        "estimated_build_hours": 80.0,
    } | over  # fmt: skip
    return ModelJudgment.model_validate(data)


def test_default_checks_still_reject_a_profile_based_feasibility_score() -> None:
    feasibility = request(
        agent="feasibility",
        dimension="feasibility",
        evidence=[],
        extras=[Extra.BUILD_HOURS],
    )
    problems = check_judgment(_judgment(), feasibility)
    assert any("must abstain" in p for p in problems)
    # Under v2 (the default) an abstention is the only valid answer without evidence.
    assert not check_judgment(_judgment(abstain=True, score=None, confidence=None), feasibility)


def test_a_fabricated_id_stays_rejected_whatever_the_prompt() -> None:
    problems = check_judgment(_judgment(evidence_ids=["card_zzz#c0"], reason="x"), request())
    assert any("not supplied" in p for p in problems)


def test_comparisons_across_prompt_versions_are_refused_or_labelled() -> None:
    rows = [
        r | {"prompt_version": "m10-prompt@v2"}
        for r in [row("a", "k1", 3.0, kind="strict", score=3.0)]
    ]
    rows += [
        r | {"prompt_version": "m10-prompt@v3"}
        for r in [row("b", "k1", 3.0, kind="strict", score=3.0)]
    ]
    assert prompt_versions(rows) == {"a": ["m10-prompt@v2"], "b": ["m10-prompt@v3"]}
    with pytest.raises(ValueError, match="different prompt versions"):
        compare(rows)
    labelled = compare(rows, allow_mixed_prompts=True)
    assert labelled["prompt_versions_differ"] is True


def test_a_row_without_a_recorded_prompt_is_never_assumed_to_match() -> None:
    rows = [
        row("a", "k1", 3.0, kind="strict", score=3.0) | {"prompt_version": "m10-prompt@v2"},
        row("b", "k1", 3.0, kind="strict", score=3.0),
    ]
    with pytest.raises(ValueError, match="unrecorded"):
        compare(rows)
    same = [r | {"prompt_version": "m10-prompt@v2"} for r in rows]
    assert compare(same)["prompt_versions_differ"] is False
