"""Golden recording and export keep private and fixture inputs out of calibration."""

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest

from scripts.capture_golden_verdicts import capture, private_path, record_at_gateway
from scripts.golden_set import GoldenCases
from tests.conftest import Harness

CASES = Path("eval/golden/cases.json")


def test_capture_rejects_fixture_runs_and_unowned_records(harness: Harness) -> None:
    case = GoldenCases.model_validate_json(CASES.read_bytes()).cases[0]
    headers = harness.with_profile()
    view = harness.validate(headers, case.idea_text)
    owner = harness.client.get("/profile", headers=headers).json()["user_id"]
    for candidate_owner in (owner, "other-owner"):
        with pytest.raises(ValueError, match="owned, successful, unmodified live-evidence"):
            capture(
                case,
                view["run_id"],
                candidate_owner,
                "pretrained",
                harness.runs,
                harness.profile.ideas,
            )


def test_recording_rejects_nonloopback_targets_and_repository_exports(tmp_path: Path) -> None:
    cases = GoldenCases.model_validate_json(CASES.read_bytes())
    with pytest.raises(ValueError, match="loopback"):
        record_at_gateway(
            "https://example.com", cases, "owner", tmp_path / "mapping.json", "base", 1
        )
    with pytest.raises(ValueError, match="outside all Git worktrees"):
        private_path(Path("eval/golden/private.jsonl"))


def test_recording_submits_all_frozen_inputs_to_the_loopback_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cases = GoldenCases.model_validate_json(CASES.read_bytes())
    submitted: list[dict[str, str]] = []
    saved_profiles: list[dict[str, Any]] = []
    keys: set[str] = set()
    client = httpx2.Client

    def route(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["Authorization"] == "Bearer synthetic-test-token"
        if request.url.path == "/api/profile":
            if request.method == "PUT":
                saved_profiles.append(json.loads(request.content))
            return httpx2.Response(200, json={"user_id": "owner"})
        if request.url.path == "/api/validate":
            submitted.append(json.loads(request.content))
            keys.add(request.headers["Idempotency-Key"])
            return httpx2.Response(
                202, json={"run_id": f"recorded-{len(submitted)}", "evidence_mode": "live"}
            )
        assert request.url.path.startswith("/api/runs/")
        return httpx2.Response(200, json={"status": "succeeded"})

    monkeypatch.setattr(
        httpx2, "Client", lambda **kwargs: client(transport=httpx2.MockTransport(route), **kwargs)
    )
    monkeypatch.setenv("IDEAXIS_GOLDEN_TOKEN", "synthetic-test-token")
    path = tmp_path / "mapping.json"
    mapping = record_at_gateway("http://127.0.0.1:18000/api", cases, "owner", path, "base", 1)
    assert len(keys) == len(mapping) == len(saved_profiles) == 24
    assert submitted == [{"idea_text": case.idea_text} for case in cases.cases]
    assert json.loads(path.read_text()) == mapping
