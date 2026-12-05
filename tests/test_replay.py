"""Replay privacy, authorization, integrity and M11 compatibility."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from scripts.manage_replays import export_file
from services.profile.models import ReplayRow
from services.profile.replays import purge_replays
from services.verdict.replay import ReplayError, load_bundle, replay
from shared.schemas.replay import MAX_REPLAY_BYTES, ReplayBundle, ReplayRules
from tests.conftest import Harness


def recorded(harness: Harness, run_id: str) -> ReplayBundle:
    run = harness.runs.get(run_id)
    assert run is not None
    raw = harness.runs.export_replay(run.user_id, run_id)
    assert raw is not None
    return load_bundle(raw.encode())


def test_recorded_run_replays_with_candidate_and_keeps_original(harness: Harness) -> None:
    headers = harness.with_profile("r@example.test")
    original = harness.validate(headers, "private idea named Pineapple that should stay hidden")
    run_id = original["run_id"]
    bundle = recorded(harness, run_id)
    candidate = ReplayRules.model_validate(
        bundle.record.rules.model_dump(mode="json")
        | {"thresholds": {"T_go": 99.0, "T_no": 50.0, "floor": 1.5, "confidence": 0.5}}
    )
    first = replay(bundle, candidate)
    assert first == replay(bundle, candidate)
    assert first.source == "recorded" and first.reproduced == first.original
    assert first.original.decision == original["verdict"]["verdict"] == "GO"
    assert first.candidate is not None and first.candidate.decision == "PIVOT"
    assert (
        harness.client.get(f"/runs/{run_id}", headers=headers).json()["verdict"]
        == original["verdict"]
    )
    protected = bundle.model_dump_json()
    assert "Pineapple" not in protected and "Authorization" not in protected
    assert not any(
        key in protected
        for key in ('"quote"', '"reason"', '"url"', '"profile"', '"input"', '"output"')
    )
    details = harness.client.get(f"/runs/{run_id}/replay", headers=headers).json()
    assert details["state"] == "ready"
    assert set(details) == {"schema_version", "run_id", "state", "expires_at"}
    raw_trace = harness.client.get(f"/runs/{run_id}/trace", headers=headers).text
    assert "document_sha256" not in raw_trace and "estimated_build_hours" not in raw_trace
    score_steps = [s for s in bundle.record.observations if s.operation == "score_dimensions"]
    assert score_steps and all(s.calls is not None for s in score_steps)


def test_replay_availability_enforces_owner_and_marks_failed_runs(harness: Harness) -> None:
    owner = harness.with_profile("owner@example.test")
    other = harness.with_profile("other@example.test")
    success = harness.validate(owner, "Replay credentials must stay hidden")
    failed = harness.validate(owner, "Bad response [mock:invalid_scorer]")
    prefix = f"/runs/{success['run_id']}/replay"
    assert harness.client.get(prefix).status_code == 401
    assert harness.client.get(prefix, headers=other).status_code == 404
    record = harness.runs.get(success["run_id"])
    assert record is not None
    other_id = harness.runs.get(harness.validate(other, "Other student's idea")["run_id"])
    assert other_id and harness.runs.export_replay(other_id.user_id, record.id) is None
    assert harness.client.get(f"/runs/{failed['run_id']}/replay", headers=owner).json()[
        "state"
    ] == ("unsupported")


def test_replay_retention_purges_payload_and_preserves_expired_status(harness: Harness) -> None:
    headers = harness.with_profile()
    run_id = harness.validate(headers, "A replay with finite retention")["run_id"]
    record = harness.runs.get(run_id)
    assert record
    with harness.sessions.begin() as session:
        row = session.get(ReplayRow, run_id)
        assert row
        now = datetime.now(UTC)
        row.expires_at = now - timedelta(seconds=1)
        session.flush()
        purge_replays(session, now)
        assert row.payload is None
    assert harness.runs.export_replay(record.user_id, run_id) is None
    details = harness.client.get(f"/runs/{run_id}/replay", headers=headers).json()
    assert details["state"] == "expired"


def test_replay_integrity_version_and_baseline_mismatch(harness: Harness) -> None:
    headers = harness.with_profile()
    bundle = recorded(harness, harness.validate(headers, "Protected validated inputs")["run_id"])
    raw = bundle.model_dump(mode="json")
    raw["record"]["inputs"]["estimated_build_hours"] += 1
    with pytest.raises(ValidationError, match="integrity"):
        ReplayBundle.model_validate(raw)
    with pytest.raises(ValidationError, match="literal_error"):
        ReplayRules.model_validate(bundle.record.rules.model_dump() | {"engine": "m11@v2"})
    with pytest.raises(ReplayError, match="size_limit"):
        load_bundle(b" " * (MAX_REPLAY_BYTES + 1))
    incomplete = bundle.record.model_copy(update={"observations": []})
    with pytest.raises(ValidationError, match="incomplete"):
        load_bundle(ReplayBundle.seal(incomplete).model_dump_json().encode())
    changed = bundle.record.original.model_copy(update={"score": 1.0})
    resealed = ReplayBundle.seal(bundle.record.model_copy(update={"original": changed}))
    with pytest.raises(ReplayError, match="original_verdict_mismatch"):
        replay(resealed)
    expired = ReplayBundle.seal(
        bundle.record.model_copy(
            update={
                "recorded_at": datetime.now(UTC) - timedelta(days=8),
                "expires_at": datetime.now(UTC) - timedelta(days=1),
            }
        )
    )
    with pytest.raises(ReplayError, match="expired"):
        replay(expired)


def test_private_export_refuses_existing_files_and_checkout(tmp_path: Path) -> None:
    path = tmp_path / "owner.replay.json"
    export_file(path, "{}")
    assert path.read_text() == "{}"
    with pytest.raises(FileExistsError):
        export_file(path, "{not written}")
    with pytest.raises(ValueError, match="protected storage"):
        export_file(Path("in-checkout.replay.json"), "{}")


def test_offline_cli_validates_bundle_and_sanitizes_invalid_input(
    harness: Harness,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json
    import sys

    from scripts.replay_validate import main

    headers = harness.with_profile()
    run_id = harness.validate(headers, "Offline CLI fixture")["run_id"]
    bundle = recorded(harness, run_id)
    path = tmp_path / "owner.replay.json"
    path.write_text(bundle.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["replay_validate", str(path)])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["kind"] == "offline_replay" and result["original_evidence_mode"] == "mock"
    assert result["original"] == result["reproduced"]
    path.write_text("SECRET-REPLAY-INPUT", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2 and "SECRET" not in capsys.readouterr().err
