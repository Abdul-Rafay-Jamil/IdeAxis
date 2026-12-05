"""Benchmark metric definitions (scripts/m10_benchmark_report.py), shared with the notebook."""

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from scripts.m10_benchmark_report import (
    assess,
    load_bundle_rows,
    reassess,
    report,
    request_key,
    summarise,
)
from shared.schemas.inference import ModelEvidence
from tests.test_model_service import GOOD, request

EIGHT = [
    ModelEvidence(evidence_id=f"card_{i}#c0", source="github", quote=f"Quote number {i}.")
    for i in range(8)
]


def out(**over: Any) -> str:
    return json.dumps(GOOD | over)


def test_a_valid_cited_output_passes_and_every_id_is_real() -> None:
    row = assess(request(), out(), tokens_out=60, max_new_tokens=400)
    assert row["outcome"] == "pass" and row["checks_pass"] and row["cited_supplied"] == 1
    assert row["unsupplied_ids"] == 0 and not row["legacy_fabricated"]


def test_a_fenced_object_is_invalid_json_but_its_citations_are_still_examined() -> None:
    text = "```json\n" + out(evidence_ids=["card_a"]) + "\n```"
    row = assess(request(), text, tokens_out=60, max_new_tokens=400)
    assert row["outcome"] == "invalid_json" and row["fenced"] and row["parseable"]
    # "card_a" is the card id of the supplied "card_a#c0": the chunk suffix was dropped.
    assert row["unsupplied_ids"] == 1 and row["unsupplied_suffix_dropped"] == 1


def test_too_many_citations_fail_the_schema_and_the_legacy_rate_missed_them() -> None:
    ids = [e.evidence_id for e in EIGHT[:7]] + ["card_invented#c0"]
    row = assess(request(evidence=EIGHT), out(evidence_ids=ids), 90, 400)
    assert row["outcome"] == "schema_invalid" and row["over_citation_cap"]
    assert row["unsupplied_ids"] == 1 and not row["legacy_fabricated"]
    every = assess(
        request(evidence=EIGHT), out(evidence_ids=[e.evidence_id for e in EIGHT]), 9, 400
    )
    assert every["cited_every_supplied"]


def test_output_cut_off_at_the_token_limit_is_reported_as_truncated() -> None:
    row = assess(request(), out()[:40], tokens_out=400, max_new_tokens=400)
    assert row["outcome"] == "truncated" and row["truncated"] and not row["parseable"]
    early = assess(request(), "not json", tokens_out=12, max_new_tokens=400)
    assert early["outcome"] == "invalid_json" and not early["truncated"]


def test_summary_rates_state_their_denominators() -> None:
    rows: list[dict[str, Any]] = [
        assess(request(), out(), 50, 400) | {"seconds": 1.0, "tokens_in": 100, "tokens_out": 50},
        assess(request(), out(evidence_ids=["card_zz#c0"]), 50, 400)
        | {"seconds": 3.0, "tokens_in": 100, "tokens_out": 50},
        assess(request(), "{oops", 400, 400)
        | {"seconds": 2.0, "tokens_in": 100, "tokens_out": 400},
        assess(request(), out(score=1.0), 50, 400)
        | {"seconds": 2.0, "tokens_in": 100, "tokens_out": 50, "target": {"score": 3.0}},
    ]
    s = summarise(rows)
    assert s["requests"] == 4 and s["parseable_rate"] == 0.75 and s["truncated"] == 1
    assert s["unsupplied_id_row_rate"] == round(1 / 3, 4)  # over parseable outputs
    assert s["legacy_fabricated_id_rate"] == 0.25  # over all requests, schema-valid only
    assert s["real_id_share"] == round(2 / 3, 4)
    assert s["labelled_rows"] == 1 and s["mae"] == 2.0 and s["within_1"] == 0.0
    assert s["latency_p50_s"] == 2.0 and s["latency_p95_s"] == 3.0
    assert s["outcomes"]["pass"] == 2 and s["outcomes"]["checks_failed"] == 1


def test_human_reference_reports_scores_and_abstention_apart_with_denominators() -> None:
    abstain = out(abstain=True, score=None, confidence=None, evidence_ids=[], reason="No evidence.")
    timing = {"seconds": 1.0, "tokens_in": 10, "tokens_out": 50}
    human_3 = {"abstain": False, "score": 3.0, "blind": False}
    human_abstain = {"abstain": True, "score": None, "blind": False}
    rows: list[dict[str, Any]] = [
        assess(request(), out(score=3.5), 50, 400) | timing | {"target": human_3},  # error 0.5
        assess(request(), out(score=1.0), 50, 400) | timing | {"target": human_3},  # error 2.0
        assess(request(), abstain, 50, 400)
        | timing
        | {"target": human_3},  # abstained, human scored
        assess(request(), "not json", 12, 400) | timing | {"target": human_3},  # unusable
        assess(request(), abstain, 50, 400) | timing | {"target": human_abstain},  # agrees
        assess(request(), out(score=2.0), 50, 400) | timing | {"target": human_abstain},  # scored
        assess(request(), out(score=2.0), 50, 400) | timing,  # no reference: ignored
    ]
    ref = summarise(rows)["human_reference"]
    assert ref["reference_rows"] == 6 and ref["reference_blind_rows"] == 0
    num, ab = ref["numeric"], ref["abstention"]
    assert num["human_score_rows"] == 4  # the numeric denominator excludes human abstentions
    assert num["model_scored_schema_valid"] == {"n": 2, "of": 4, "rate": 0.5}
    assert num["model_abstained"] == {"n": 1, "of": 4, "rate": 0.25}
    assert num["no_usable_output"] == {"n": 1, "of": 4, "rate": 0.25}
    assert num["mae"] == 1.25 and num["mae_rows"] == 2 and num["mean_signed_error"] == -0.75
    assert num["within_1_of_scored"] == {"n": 1, "of": 2, "rate": 0.5}
    assert num["within_1_of_all_human_score_rows"] == {"n": 1, "of": 4, "rate": 0.25}
    assert ab["human_abstain_rows"] == 2 and ab["readable_rows"] == 5 and ab["unreadable_rows"] == 1
    assert ab["agreement"] == {"n": 3, "of": 5, "rate": 0.6}  # the unreadable row is excluded
    assert ab["human_abstains_the_model_abstained_on"] == {"n": 1, "of": 2, "rate": 0.5}
    assert ab["model_abstained_where_human_scored"] == {"n": 1, "of": 3, "rate": round(1 / 3, 4)}
    assert summarise(rows[-1:])["human_reference"] is None


def write_bundle(tmp_path: Path, rows: list[dict[str, Any]]) -> Path:
    path = tmp_path / "bundle.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("data/requests.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_bundle_rows_load_from_a_zip_or_an_extracted_directory(tmp_path: Path) -> None:
    rows = [{"probe": "p1", "request": request().model_dump(mode="json")}]
    zipped = write_bundle(tmp_path, rows)
    extracted = tmp_path / "input" / "ideaxis-m10-bundle"
    (extracted / "data").mkdir(parents=True)
    (extracted / "data" / "requests.jsonl").write_text(json.dumps(rows[0]) + "\n")
    assert load_bundle_rows(zipped) == load_bundle_rows(tmp_path / "input") == rows
    with pytest.raises(FileNotFoundError):
        load_bundle_rows(tmp_path / "input" / "ideaxis-m10-bundle" / "data" / "nothing")


def test_reassessment_joins_by_key_or_by_position_and_keeps_no_text() -> None:
    req = request()
    bundle = [{"probe": "p1", "request": req.model_dump(mode="json")}]
    keyed = {"candidate": "m", "request_key": request_key(req), "text": out(), "tokens_out": 9}
    legacy = {"candidate": "n", "probe": "p1", "dimension": "demand_pain", "text": out(),
              "tokens_out": 9, "seconds": 1.0}  # fmt: skip
    rows = reassess([keyed, legacy], bundle, 400)
    assert [r["outcome"] for r in rows] == ["pass", "pass"]
    text = json.dumps(report(rows))
    assert "Flashcards app" not in text and "card_a#c0 shows" not in text
    with pytest.raises(ValueError, match="line up"):
        reassess([legacy | {"probe": "other"}], bundle, 400)


def test_request_key_changes_when_the_evidence_changes() -> None:
    assert request_key(request()) == request_key(request())
    assert request_key(request()) != request_key(request(evidence=EIGHT))
