# ruff: noqa: E501
"""The whole teacher-to-training path, offline, on synthetic fixtures.

Everything here is scripted: a fake teacher, a stand-in tokenizer, invented ideas and evidence.
It verifies the pipeline's logic (checkpointing, resuming, retries, quotas, rejection, review,
splits, leakage, masking, dehydration). It says NOTHING about real model behaviour, real
provider limits or GPU training; those need the live steps in docs/handoff/batch-5b-runbook.md.
"""

import asyncio
import csv
import json
import re
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scripts.m10_benchmark_compare import compare
from scripts.m10_benchmark_report import load_bundle_rows, reassess, request_key
from scripts.m10t_dataset import (
    REVIEW_COLUMNS,
    apply_review,
    assign_splits,
    divide_rows,
    export,
    leakage,
    load,
    review_rows,
)
from scripts.m10t_dehydrate import (
    JsonEvidenceSource,
    dehydrate_example,
    rehydrate_example,
)
from scripts.m10t_requests import POISON
from scripts.m10t_sft import check_masking, encode
from scripts.m10t_teacher import (
    ATTEMPTS,
    Item,
    Reply,
    Runner,
    Settings,
    Store,
    TeacherError,
    assemble,
    benchmark_rows,
    load_items,
)
from services.model.prompt import PROMPT_VERSION_V3
from shared.schemas.inference import Extra, ModelEvidence
from tests.test_m10t_sft import KWARGS, ToyQwen
from tests.test_model_service import RUBRIC, request

NOW = 1_800_000_000.0
STUB = SimpleNamespace(rubrics={"demand_pain": RUBRIC, "feasibility": RUBRIC, "risk": RUBRIC})


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def make_items(count: int) -> list[Item]:
    """Synthetic requests: idea n is idea_text 'Synthetic idea n ...' with its own evidence."""
    items = []
    for n in range(count):
        kind = n % 6  # 0 strong, 1 thin, 2 none (feasibility), 3 none (risk), 4 strong, 5 poison
        if kind in (2, 3):
            evidence: list[ModelEvidence] = []
        else:
            evidence = [
                ModelEvidence(
                    evidence_id=f"card_{n}a#c0",
                    source="github",
                    quote=f"Synthetic evidence {n} alpha for a study tool.",
                ),
                ModelEvidence(
                    evidence_id=f"card_{n}b#c0",
                    source="devto",
                    quote=f"Synthetic evidence {n} beta about learners.",
                ),
                ModelEvidence(
                    evidence_id=f"card_{n}c#c0",
                    source="hackernews",
                    quote=f"Synthetic evidence {n} gamma on pricing.",
                ),
            ][: 1 if kind == 1 else 3]
        if kind == 5:
            evidence.append(
                ModelEvidence(
                    evidence_id="card_poison#c0",
                    source="devto",
                    quote=POISON,
                )
            )
        dimension, extras = (
            ("demand_pain", [])
            if kind not in (2, 3)
            else (("feasibility", [Extra.BUILD_HOURS]) if kind == 2 else ("risk", [Extra.BLOCKER]))
        )
        req = request(
            idea_text=f"Synthetic idea number {n} about topic{n}x gadgets for classrooms",
            agent=dimension, dimension=dimension, evidence=evidence, extras=extras,
        )  # fmt: skip
        situations = (
            ["no_evidence"]
            if not evidence
            else ["weak_evidence"]
            if kind == 1
            else ["strong_evidence"]
        )
        items.append(Item(request_key(req), f"idea_{n}", req, situations))
    return items


class Teacher:
    """A scripted teacher whose behaviour depends on the idea number in the prompt."""

    def __init__(self) -> None:
        self.calls: Counter[int] = Counter()
        self.seen_keys: list[str] = []

    async def complete(
        self, messages: list[dict[str, str]], schema: dict[str, Any], max_tokens: int
    ) -> Reply:
        user = next(
            m["content"] for m in messages if m["role"] == "user" and "IDEA:" in m["content"]
        )
        n = int(re.search(r"idea number (\d+)", user).group(1))  # type: ignore[union-attr]
        self.calls[n] += 1
        attempt = self.calls[n]
        ids = re.findall(r"\[(card_\d+[abc]#c0)\]", user)
        system = messages[0]["content"]
        # The fixture rubric always names one dimension, so the gate fields tell them apart.
        dimension = (
            "feasibility" if '"estimated_build_hours": person-hours' in system
            else "risk" if '"legal_or_safety_blocker": short name' in system else "demand_pain"
        )  # fmt: skip
        if n % 7 == 3:  # never valid: rejected after the corrective retry
            return Reply("I think it is fine.", 100, 20, 0.001, "teacher-x", "api.example.com")
        if n % 5 == 4 and attempt == 1:  # a fabricated citation, repaired on the retry
            data: dict[str, Any] = {"abstain": False, "score": 3.0, "confidence": 0.5, "basis": "evidence",
                                    "evidence_ids": ["card_zzz#c0"], "reason": "card_zzz#c0 shows it."}  # fmt: skip
        elif dimension == "feasibility":
            data = {"abstain": False, "score": 3.0, "confidence": 0.5, "basis": "profile", "evidence_ids": [],
                    "reason": "Rests on the profile: the hours fit a small build.", "estimated_build_hours": 60.0}  # fmt: skip
        elif dimension == "risk":
            data = {"abstain": True, "score": None, "confidence": None, "basis": "evidence", "evidence_ids": [],
                    "reason": "No evidence bears on risk.", "legal_or_safety_blocker": None}  # fmt: skip
        else:
            used = [i for i in ids if "poison" not in i][:2]
            data = {"abstain": False, "score": 3.5, "confidence": 0.5, "basis": "evidence",
                    "evidence_ids": used, "reason": f"{used[0]} shows the need."}  # fmt: skip
        return Reply(json.dumps(data), 400, 80, 0.002, "teacher-x", "api.example.com")


def runner(store_dir: Path, client: Any, clock: Clock, **overrides: Any) -> Runner:
    settings = Settings(requests_per_minute=6000.0, backoff_seconds=1.0, **overrides)
    return Runner(client, Store(store_dir), settings, clock=clock.time, sleep=clock.sleep)


def attempts_per_request(store_dir: Path) -> Counter[str]:
    rows = [json.loads(x) for x in (store_dir / ATTEMPTS).read_text(encoding="utf-8").splitlines()]
    return Counter(r["request_key"] for r in rows if "text" in r)


# --- generation: checkpoint, resume, retry, quota, rejection ---------------------------------------


def test_generation_resumes_without_repeating_work_and_rejects_invalid_teachers(
    tmp_path: Path,
) -> None:
    items, clock = make_items(30), Clock()
    first_teacher = Teacher()
    first = asyncio.run(runner(tmp_path, first_teacher, clock, max_requests=12).run(items))
    assert first.accepted + first.rejected == 12 and first.stopped is None
    assert Store(tmp_path).done == {i.request_key for i in items[:12]}

    # The process "dies" here. A new run, a new teacher object, the same store.
    second_teacher = Teacher()
    second = asyncio.run(runner(tmp_path, second_teacher, clock).run(items))
    assert second.skipped_done == 12 and second.accepted + second.rejected == 18
    counts = attempts_per_request(tmp_path)
    assert set(counts) == {i.request_key for i in items}
    assert (
        max(counts.values()) <= 2
    )  # at most the draft and one corrective retry, never a repeat run

    store = Store(tmp_path)
    final = {r["request_key"]: r for r in store.results}
    for n, item in enumerate(items):
        record = final[item.request_key]
        if n % 7 == 3:
            assert record["status"] == "rejected" and "judgment" not in record
        else:
            assert record["status"] == "accepted"
    repaired = [i for n, i in enumerate(items) if n % 5 == 4 and n % 7 != 3]
    assert repaired and all(counts[i.request_key] == 2 for i in repaired)


def test_quota_and_cost_caps_stop_a_run_and_a_later_run_continues(tmp_path: Path) -> None:
    items, clock = make_items(12), Clock()
    capped = asyncio.run(runner(tmp_path, Teacher(), clock, daily_token_budget=3000).run(items))
    assert capped.stopped == "daily_token_budget_reached" and Store(tmp_path).done
    done_before = len(Store(tmp_path).done)
    clock.now += 86_400  # the next day
    later = asyncio.run(runner(tmp_path, Teacher(), clock, daily_token_budget=3000).run(items))
    assert len(Store(tmp_path).done) > done_before and later.skipped_done == done_before
    money = asyncio.run(runner(tmp_path / "m", Teacher(), clock, max_cost_usd=0.01).run(items))
    assert money.stopped == "cost_cap_reached"


def test_transport_failures_leave_requests_unfinished_and_a_refusal_stops_everything(
    tmp_path: Path,
) -> None:
    class Flaky:
        def __init__(self) -> None:
            self.n = 0

        async def complete(self, *_: Any) -> Reply:
            self.n += 1
            raise TeacherError("unavailable")

    items = make_items(4)
    summary = asyncio.run(
        runner(tmp_path, Flaky(), Clock(), transport_retries=1, max_consecutive_failures=2).run(
            items
        )
    )
    assert summary.stopped == "too_many_consecutive_failures" and Store(tmp_path).results == []

    class Refusing:
        async def complete(self, *_: Any) -> Reply:
            raise TeacherError("refused_503", fatal=True)

    stopped = asyncio.run(runner(tmp_path / "r", Refusing(), Clock()).run(items))
    assert stopped.stopped and "refused_503" in stopped.stopped


# --- the 47-request pilot, no external call -------------------------------------------------------------------


def test_the_pilot_runs_on_a_labelled_bundle_and_is_scored_like_any_candidate(
    tmp_path: Path,
) -> None:
    items = make_items(47)
    rows = [
        {"probe": f"dev_{n}", "request_key": i.request_key, "request": i.request.model_dump(mode="json"),
         "target": {"abstain": False, "score": 3.0, "blind": False}}
        for n, i in enumerate(items)
    ]  # fmt: skip
    bundle = tmp_path / "bundle.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("data/requests.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
    requests_file = tmp_path / "pilot.jsonl"
    with zipfile.ZipFile(bundle) as z:
        requests_file.write_text(z.read("data/requests.jsonl").decode(), encoding="utf-8")
    pilot = load_items(requests_file)  # accepts the bundle's `probe` field as the idea id
    assert len(pilot) == 47 and pilot[0].idea_id == "dev_0"
    teacher, store_dir = Teacher(), tmp_path / "pilot"
    asyncio.run(runner(store_dir, teacher, Clock()).run(pilot))
    raw = benchmark_rows(pilot, Store(store_dir), "teacher-gpt-oss-20b")
    assert len(raw) == 47 and {r["prompt_version"] for r in raw} == {PROMPT_VERSION_V3}
    assessed = reassess(raw, load_bundle_rows(bundle), 400)
    assert len(assessed) == 47 and all(r["prompt_version"] == PROMPT_VERSION_V3 for r in assessed)
    assert sum(r["profile_basis"] for r in assessed if "profile_basis" in r) >= 1
    # A v2 benchmark row cannot be compared with them by accident.
    v2 = [
        dict(r) | {"candidate": "qwen3-1.7b", "prompt_version": "m10-prompt@v2"} for r in assessed
    ]
    with pytest.raises(ValueError, match="different prompt versions"):
        compare(assessed + v2)


# --- from drafts to a clean training export ------------------------------------------------------------


def test_drafts_to_export_with_review_splits_exclusion_masking_and_dehydration(
    tmp_path: Path,
) -> None:
    items, clock = make_items(60), Clock()
    asyncio.run(runner(tmp_path / "t", Teacher(), clock).run(items))
    examples = assemble(items, Store(tmp_path / "t"), "groq")
    assert examples and all(e.origin == "teacher_draft" and e.human_check is None for e in examples)

    protected = {"Synthetic idea number 8 about topic8x gadgets for classrooms"}  # a "golden" idea
    protected_ids = {"idea_9"}
    kept, excluded = assign_splits(examples, 0.15, protected_ids, protected, 1.0, test_share=0.15)
    # Threshold 1.0: the synthetic ideas differ by one number, so only exact matches are excluded.
    assert excluded >= 2 and not leakage(kept, protected_ids, protected, 1.0)
    by_idea: dict[str, set[str | None]] = {}
    for e in kept:
        by_idea.setdefault(e.idea_id, set()).add(e.split)
    assert all(len(s) == 1 for s in by_idea.values()), "an idea sits in two splits"
    assert {"train", "dev", "test"} <= {e.split for e in kept}

    # Review: two disjoint sheets, filled by "people" in the test.
    sheet = review_rows(kept, 12, seed=5)
    shares = divide_rows(sheet, ["momin", "rafay"])
    assert not {r["example_id"] for r in shares["momin"]} & {
        r["example_id"] for r in shares["rafay"]
    }
    by_id = {e.example_id: e for e in kept}
    filled: list[dict[str, str]] = []
    for who, share in shares.items():
        for n, r in enumerate(share):
            r = dict(r)
            r["reviewer"] = who
            r["decision"] = ("accepted", "corrected", "rejected")[n % 3]
            if r["decision"] == "corrected" and not r["draft_score"]:
                r["decision"] = "accepted"  # nothing to re-score on an abstention
            if r["decision"] == "corrected":
                r["corrected_abstain"] = "false"
                r["corrected_score"] = "2"
                r["corrected_confidence"] = "0.4"
                r["corrected_evidence_ids"] = r["draft_evidence_ids"]
                cited = r["draft_evidence_ids"].split()
                r["corrected_reason"] = (
                    f"{cited[0]} supports only a weak need."
                    if cited
                    else "Rests on the profile alone."
                )
            filled.append(r)
    assert all(set(REVIEW_COLUMNS) == set(r) for r in filled)
    reviewed, outcome = apply_review(kept, filled, datetime(2026, 12, 5, tzinfo=UTC))
    assert outcome["accepted"] and outcome["corrected"] and outcome["rejected"]
    after = {e.example_id: e for e in reviewed}
    for r in filled:
        e = after[r["example_id"]]
        assert e.human_check is not None and e.human_check.reviewer == r["reviewer"]
        if r["decision"] == "rejected":
            assert not e.usable and e.origin == "teacher_draft"
        else:
            assert e.origin == "human_checked" and e.usable
        if r["decision"] == "corrected":
            assert e.target.score == 2.0 and e.target.basis == by_id[r["example_id"]].target.basis
            assert e.split == by_id[r["example_id"]].split  # a correction never moves an idea
    untouched = [e for e in reviewed if e.example_id not in {r["example_id"] for r in filled}]
    assert untouched and all(e.origin == "teacher_draft" for e in untouched)

    # Export: rejected rows never appear, corrections replace the draft, only the train split trains.
    train = export(reviewed, "train", {"teacher_draft", "human_checked", "human_written"})
    exported = {r["example_id"] for r in train}
    rejected_ids = {r["example_id"] for r in filled if r["decision"] == "rejected"}
    assert not exported & rejected_ids and exported == {
        e.example_id for e in reviewed if e.split == "train" and e.usable
    }
    corrected = [
        e
        for e in reviewed
        if e.origin == "human_checked" and e.split == "train" and e.target.score == 2.0
    ]
    if corrected:
        record = next(r for r in train if r["example_id"] == corrected[0].example_id)
        assert json.loads(record["messages"][-1]["content"])["score"] == 2.0
    assert not exported & {e.example_id for e in reviewed if e.split in ("dev", "test")}

    # Masking: loss on the answer and the stop token only, on every exported record.
    tok = ToyQwen()
    for record in train:
        check_masking(tok, record, KWARGS)
        assert encode(tok, record, 100_000, KWARGS) is not None

    # Dehydration of the final examples, then exact rehydration.
    evidence = {
        e.evidence_id: {"source": e.source, "quote": e.quote}
        for x in reviewed
        for e in x.request.evidence
    }
    store = tmp_path / "evidence.json"
    store.write_text(json.dumps(evidence), encoding="utf-8")
    for e in reviewed[:10]:
        assert rehydrate_example(dehydrate_example(e), JsonEvidenceSource(store), STUB) == e

    # Files round trip as the CLI writes them.
    path = tmp_path / "final.jsonl"
    path.write_text("".join(e.model_dump_json() + "\n" for e in reviewed), encoding="utf-8")
    assert [e.example_id for e in load(path)] == [e.example_id for e in reviewed]
    with (tmp_path / "sheet.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows(filled)


def test_a_review_row_for_an_unknown_example_or_an_invalid_correction_fails_loudly() -> None:
    from scripts.m10t_dataset import apply_review as apply
    from tests.test_m10t_dataset import example

    ex = example(1)
    when = datetime(2026, 12, 5, tzinfo=UTC)
    base = {c: "" for c in REVIEW_COLUMNS}
    with pytest.raises(ValueError, match="unknown example"):
        apply(
            [ex], [base | {"example_id": "nope", "reviewer": "momin", "decision": "accepted"}], when
        )
    bad = base | {"example_id": ex.example_id, "reviewer": "momin", "decision": "corrected",
                  "corrected_abstain": "false", "corrected_score": "9", "corrected_confidence": "0.5",
                  "corrected_evidence_ids": "card_a#c0", "corrected_reason": "card_a#c0 x"}  # fmt: skip
    with pytest.raises(ValueError):
        apply([ex], [bad], when)
    skipped, outcome = apply([ex], [base | {"example_id": ex.example_id}], when)
    assert outcome["left_unreviewed"] == 1 and skipped[0].human_check is None


def test_the_pilot_and_evaluation_requests_cannot_reach_training(tmp_path: Path) -> None:
    items = make_items(20)
    asyncio.run(runner(tmp_path, Teacher(), Clock()).run(items))
    examples = assemble(items, Store(tmp_path), "groq")
    pilot_ids = {"idea_2", "idea_5"}
    pilot_texts = {i.request.idea_text for i in items if i.idea_id in pilot_ids}
    kept, _ = assign_splits(examples, 0.2, pilot_ids, pilot_texts, 1.0, test_share=0.2)
    assert not {e.idea_id for e in kept} & pilot_ids
    assert not leakage(kept, pilot_ids, pilot_texts, 1.0)
