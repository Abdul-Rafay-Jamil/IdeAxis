"""Dehydrated storage (D8): no quotes in Git, exact rehydration, loud failures."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scripts.m10_benchmark_report import request_key
from scripts.m10t_dehydrate import (
    INJECTION_ID,
    EvidenceChanged,
    JsonEvidenceSource,
    KbEvidenceSource,
    MissingEvidence,
    assert_publishable,
    dehydrate_example,
    dehydrate_request,
    dehydrate_rows,
    rehydrate_example,
    rehydrate_request,
    rehydrate_rows,
)
from scripts.m10t_requests import POISON, with_injection
from services.kb.store import MemoryKnowledgeStore
from shared.schemas.inference import ModelEvidence, ModelScoreRequest
from tests.test_m10t_dataset import example
from tests.test_model_service import RUBRIC, request

ROOT = Path(__file__).resolve().parents[1]
# The fixtures use a synthetic rubric, so the rubric set is stubbed (the real one is used live).
RUBRICS = SimpleNamespace(rubrics={"demand_pain": RUBRIC})


def store(tmp_path: Path, req: ModelScoreRequest) -> JsonEvidenceSource:
    path = tmp_path / "evidence.json"
    path.write_text(
        json.dumps({e.evidence_id: {"source": e.source, "quote": e.quote} for e in req.evidence}),
        encoding="utf-8",
    )
    return JsonEvidenceSource(path)


def test_a_dehydrated_request_holds_references_not_quotes() -> None:
    req = request()
    data = dehydrate_request(req)
    text = json.dumps(data)
    assert all(e.quote not in text for e in req.evidence)
    assert data["rubric"] == {"dimension": "demand_pain", "version": req.rubric.version}
    assert {r["evidence_id"] for r in data["evidence"]} == {e.evidence_id for e in req.evidence}
    assert all(len(r["quote_sha256"]) == 64 for r in data["evidence"])
    assert "anchors" not in text


def test_rehydration_rebuilds_the_exact_request(tmp_path: Path) -> None:
    req = request()
    rebuilt = rehydrate_request(dehydrate_request(req), store(tmp_path, req), RUBRICS)
    assert rebuilt == req and request_key(rebuilt) == request_key(req)


def test_the_injected_item_is_rebuilt_from_a_constant_not_from_a_store(tmp_path: Path) -> None:
    poisoned = with_injection(request())
    clean_store = store(tmp_path, request())  # the store never held the injected item
    rebuilt = rehydrate_request(dehydrate_request(poisoned), clean_store, RUBRICS)
    assert rebuilt.evidence[-1].evidence_id == INJECTION_ID and rebuilt.evidence[-1].quote == POISON
    assert rebuilt == poisoned


def test_a_missing_evidence_reference_fails_clearly(tmp_path: Path) -> None:
    req = request()
    data = dehydrate_request(req)
    path = tmp_path / "partial.json"
    first = req.evidence[0]
    path.write_text(json.dumps({first.evidence_id: {"source": first.source, "quote": first.quote}}))
    with pytest.raises(MissingEvidence, match="evidence not found"):
        rehydrate_request(data, JsonEvidenceSource(path), RUBRICS)
    empty = tmp_path / "empty.json"
    empty.write_text("{}")
    with pytest.raises(MissingEvidence):
        rehydrate_request(data, JsonEvidenceSource(empty), RUBRICS)


def test_a_changed_quote_or_rubric_is_never_accepted_silently(tmp_path: Path) -> None:
    req = request()
    data = dehydrate_request(req)
    path = tmp_path / "changed.json"
    changed = {e.evidence_id: {"source": e.source, "quote": e.quote} for e in req.evidence}
    changed[req.evidence[0].evidence_id]["quote"] += " (edited)"
    path.write_text(json.dumps(changed))
    with pytest.raises(EvidenceChanged, match="differs from the one the model saw"):
        rehydrate_request(data, JsonEvidenceSource(path), RUBRICS)
    old_rubric = data | {"rubric": data["rubric"] | {"version": "demand_pain@v0"}}
    with pytest.raises(EvidenceChanged, match="rubric"):
        rehydrate_request(old_rubric, store(tmp_path, req), RUBRICS)


def test_rows_must_reproduce_their_request_key(tmp_path: Path) -> None:
    req = request()
    row = {"idea_id": "i1", "request_key": request_key(req), "request": req.model_dump(mode="json"),
           "situations": ["strong_evidence"]}  # fmt: skip
    dry = dehydrate_rows([row])
    assert dry[0]["schema"] == "ideaxis.m10t.dehydrated/1" and '"quote"' not in json.dumps(dry)
    wet = rehydrate_rows(dry, store(tmp_path, req), RUBRICS)
    assert wet == [row]
    bad = [dry[0] | {"request_key": "0" * 16}]
    with pytest.raises(EvidenceChanged, match="another request_key"):
        rehydrate_rows(bad, store(tmp_path, req), RUBRICS)


def test_an_example_whose_target_copies_the_evidence_cannot_be_dehydrated() -> None:
    long_quote = "Students keep asking for a simple tool that turns lecture slides into quiz cards"
    long = request().model_copy(update={"evidence": [
        ModelEvidence(evidence_id="card_a#c0", source="github", quote=long_quote)
    ]})  # fmt: skip
    copied = " ".join(long_quote.split()[:9])
    target = {"abstain": False, "score": 3.0, "confidence": 0.5, "evidence_ids": ["card_a#c0"],
              "reason": f"card_a#c0 says {copied}"}  # fmt: skip
    with pytest.raises(ValueError, match="repeats 8"):
        dehydrate_example(example(1, request=long, target=target))
    own_words = target | {"reason": "card_a#c0 shows students want slide-to-quiz tools."}
    assert dehydrate_example(example(2, request=long, target=own_words))["schema"]


def test_an_example_round_trips_with_its_human_check(tmp_path: Path) -> None:
    check = {"reviewer": "momin", "checked_at": "2026-12-05T00:00:00Z", "decision": "accepted"}
    ex = example(1, origin="human_checked", human_check=check, split="test")
    dry = dehydrate_example(ex)
    assert_publishable(json.dumps(dry))
    wet = rehydrate_example(dry, store(tmp_path, ex.request), RUBRICS)
    assert wet == ex and wet.human_check is not None and wet.split == "test"


def test_the_knowledge_base_source_cuts_quotes_as_retrieval_does() -> None:
    from services.kb.store import CardRow, ChunkRow

    mem = MemoryKnowledgeStore()
    long_text = "word " * 400
    card = CardRow.__new__(CardRow)  # only the fields the source reads
    object.__setattr__(card, "primary_source", "github") if False else None
    chunk = ChunkRow(id="card_k#c0", card_id="card_k", index=0, text=long_text, embedding=[0.0],
                     embedding_model="t")  # fmt: skip
    mem.chunk_rows["card_k#c0"] = chunk
    card.__dict__.update(primary_source="github")
    mem.cards["card_k"] = card
    found = KbEvidenceSource(mem).lookup(["card_k#c0", "card_missing#c0"])
    platform, quote = found["card_k#c0"]
    assert platform == "github" and len(quote) <= 600 and "card_missing#c0" not in found


def test_publishable_guard_rejects_quotes_private_paths_and_keys() -> None:
    assert_publishable(json.dumps({"evidence": [{"evidence_id": "a#c0", "quote_sha256": "x"}]}))
    cases: list[Any] = [
        {"evidence": [{"quote": "third-party text"}]},
        {"note": "E:\\ideaxis-artifacts\\m10t"},
        {"note": "gsk_" + "a" * 20},
        {"note": "sk-" + "b" * 24},
    ]
    for bad in cases:
        with pytest.raises(ValueError):
            assert_publishable(json.dumps(bad))


# --- what is committed ---


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)
    return out.stdout.splitlines()


def test_the_committed_dehydrated_requests_hold_no_quote_path_or_key() -> None:
    path = ROOT / "eval/m10t/requests.dehydrated.jsonl"
    if not path.exists():
        pytest.skip("no dehydrated requests committed")
    assert_publishable(path.read_text(encoding="utf-8"))


def test_no_private_training_artifact_is_tracked_by_git() -> None:
    private = ("attempts.jsonl", "results.jsonl", "requests.jsonl", "evidence.json")
    for name in tracked():
        base = name.rsplit("/", 1)[-1]
        assert base not in private or name == "eval/golden/cases.json", name
        assert not base.startswith("raw-") and not base.endswith((".chat.jsonl", ".safetensors"))
        assert not base.endswith(".rehydrated.jsonl") and "adapter_model" not in base
        assert not (base.startswith("ideaxis-m10-") and base.endswith(".zip")), name


def test_gitignore_covers_the_private_training_artifacts() -> None:
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (
        "attempts.jsonl",
        "raw-*.jsonl",
        "*.chat.jsonl",
        "adapter_model*",
        "*.rehydrated.jsonl",
    ):
        assert pattern in ignore
