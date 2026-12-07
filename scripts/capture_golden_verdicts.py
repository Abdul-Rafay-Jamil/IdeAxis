"""Export genuine M11 requests for frozen cases from protected M2 records."""

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

import httpx2
from pydantic import ConfigDict

from scripts.golden_set import GoldenCase, GoldenCases
from services.profile.db import create_db_engine, create_session_factory
from services.profile.repositories import SqlIdeaRepository, SqlRunRepository
from services.verdict.challenges import apply_challenge
from services.verdict.rules import VerdictSettings
from shared.report_files import read_json
from shared.schemas.api import ProfileInput
from shared.schemas.common import Contract, VersionTag
from shared.schemas.ideas import StudentProfile
from shared.schemas.runs import RunState, TraceRecord, Workflow
from shared.schemas.verdict import VerdictRequest
from shared.schemas.verdict_analysis import ChallengeRequest
from shared.scoring_kind import scoring_kind


class CaptureCohort(Contract):
    model_config = ConfigDict(frozen=True)

    model: VersionTag
    prompt: VersionTag
    rubric: VersionTag
    workflow: VersionTag


def observed_cohort(
    request: VerdictRequest, traces: Sequence[TraceRecord], kind: str
) -> CaptureCohort:
    tags = {score.model for score in request.scores}
    prompts = set()
    configurations = set()
    for trace in traces:
        if trace.operation == "score_dimensions":
            tags.update(trace.models or ())
            if trace.model_calls:
                prompts.add(trace.prompt_version)
        if trace.operation == "validate_started":
            configurations.add(trace.config_version)
    if len(tags) != 1 or any(scoring_kind(tag) != kind for tag in tags):
        raise ValueError("the run lacks a single verified scorer kind and model revision")
    if len(prompts) != 1 or None in prompts:
        raise ValueError("the run lacks a single observed scoring prompt version")
    if len(configurations) != 1 or None in configurations:
        raise ValueError("the run lacks a single observed workflow configuration")
    return CaptureCohort.model_validate(
        {
            "model": next(iter(tags)),
            "prompt": next(iter(prompts)),
            "rubric": request.rubrics_version,
            "workflow": next(iter(configurations)),
        }
    )


def capture(
    case: GoldenCase,
    run_id: str,
    owner: str,
    kind: str,
    runs: SqlRunRepository,
    ideas: SqlIdeaRepository,
) -> tuple[VerdictRequest, CaptureCohort]:
    record = runs.get(run_id, owner)
    if (
        record is None
        or record.workflow != Workflow.VALIDATE
        or record.status != RunState.SUCCEEDED
        or record.evidence_mode != "live"
        or record.clarification_answer is not None
        or record.idea_id is None
        or record.idea_version is None
    ):
        raise ValueError("requires an owned, successful, unmodified live-evidence Validate run")
    expected = StudentProfile.model_validate({"user_id": owner} | case.profile)
    excluded = {"user_id", "version"}
    text = ideas.version_text(record.idea_id, record.idea_version)
    if text != case.idea_text or record.profile.model_dump(exclude=excluded) != expected.model_dump(
        exclude=excluded
    ):
        raise ValueError("stored case text or profile does not match the frozen case")
    context = runs.evaluation(run_id, record.idea_id)
    if context is None:
        raise ValueError("the persisted M11 inputs are missing")
    request = context.baseline
    if (request.run_id, request.idea_id, request.version) != (
        run_id,
        record.idea_id,
        record.idea_version,
    ) or request.profile != record.profile:
        raise ValueError("stored M11 input identity does not match its run")
    cohort = observed_cohort(request, runs.traces(run_id), kind)
    if context.accepted:
        applied = apply_challenge(
            ChallengeRequest(baseline=request, accepted_objections=context.accepted),
            VerdictSettings(),
        )
        request = request.model_copy(update={"scores": applied.adjusted.scores})
    return request, cohort


def private_path(output: Path) -> Path:
    destination = output.resolve()
    root = Path(__file__).resolve().parents[1]
    if destination.is_relative_to(root) or any((p / ".git").exists() for p in destination.parents):
        raise ValueError("write request exports outside all Git worktrees")
    return destination


def record_at_gateway(
    gateway: str, cases: GoldenCases, owner: str, mapping_path: Path, cohort: str, timeout: int
) -> dict[str, str]:
    """Submit the frozen content without reading expected labels or approving any spending."""
    url = urlsplit(gateway)
    if (
        url.scheme not in {"http", "https"}
        or url.hostname not in {"localhost", "127.0.0.1", "::1"}
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path.rstrip("/") not in {"", "/api"}
    ):
        raise ValueError("use an authorized loopback gateway")
    mapping_path = private_path(mapping_path)
    if mapping_path.exists():
        raise ValueError(
            "use a new mapping path and reuse the cohort key to recover submitted cases"
        )
    token = os.environ["IDEAXIS_GOLDEN_TOKEN"]
    mapping: dict[str, str] = {}
    with httpx2.Client(
        base_url=gateway.rstrip("/"),
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
        trust_env=False,
    ) as client:
        # Require a preconfigured dedicated evaluation profile before making changes.
        profile = client.get("/profile").raise_for_status().json()
        if profile["user_id"] != owner:
            raise ValueError("bearer identity does not match the dedicated evaluation owner")
        descriptor = os.open(mapping_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write("{}\n")
        for case in cases.cases:
            profile_input = ProfileInput.model_validate(case.profile)
            client.put("/profile", json=profile_input.model_dump(mode="json")).raise_for_status()
            key = hashlib.sha256(f"{cases.dataset_id}:{cohort}:{case.case_id}".encode()).hexdigest()
            accepted = (
                client.post(
                    "/validate",
                    json={"idea_text": case.idea_text},
                    headers={"Idempotency-Key": key},
                )
                .raise_for_status()
                .json()
            )
            if accepted["evidence_mode"] != "live":
                raise ValueError("recording requires a real evidence provider")
            run_id = accepted["run_id"]
            mapping[case.case_id] = run_id
            mapping_path.write_text(json.dumps(mapping) + "\n", encoding="utf-8")
            until = monotonic() + timeout
            while monotonic() < until:
                status = client.get(f"/runs/{run_id}").raise_for_status().json()["status"]
                if status == "succeeded":
                    break
                if status not in {"queued", "running"}:
                    raise ValueError(f"{case.case_id} is paused or failed; inspect its run")
                sleep(3)
            else:
                raise ValueError(f"{case.case_id} exceeded the local recording deadline")
    return mapping


def export(cases: GoldenCases, mapping: dict[str, str], owner: str, kind: str, output: Path) -> int:
    destination = private_path(output)
    known = {case.case_id: case for case in cases.cases}
    if (
        len(known) != 24
        or len(mapping) != len(set(mapping.values()))
        or set(mapping) - known.keys()
        or not mapping
    ):
        raise ValueError("supply unique run IDs for known cases in the frozen set")
    engine = create_db_engine(os.environ["IDEAXIS_PROFILE_DATABASE_URL"])
    lines = []
    cohorts: set[CaptureCohort] = set()
    try:
        sessions = create_session_factory(engine)
        runs, ideas = SqlRunRepository(sessions), SqlIdeaRepository(sessions)
        for case_id, run_id in sorted(mapping.items()):
            try:
                request, cohort = capture(known[case_id], run_id, owner, kind, runs, ideas)
            except ValueError as error:
                print(f"{case_id}: {error}.", file=sys.stderr)
                continue
            cohorts.add(cohort)
            lines.append(
                json.dumps(
                    {
                        "case_id": case_id,
                        "request": request.model_dump(mode="json"),
                        "cohort": cohort.model_dump(mode="json"),
                    }
                )
            )
    finally:
        engine.dispose()
    if not lines or len(cohorts) != 1:
        raise ValueError("no single consistent scorer cohort was captured")
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    print(f"Captured {len(lines)}/24 frozen M11 requests ({kind}).")
    return int(len(lines) != 24)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("eval/golden/cases.json"))
    parser.add_argument(
        "--mapping", type=Path, required=True, help="private JSON object: case ID to run ID"
    )
    parser.add_argument("--owner", required=True, help="evaluation account ID")
    parser.add_argument(
        "--scoring-kind", choices=("pretrained", "finetuned", "hosted"), required=True
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--record-gateway", help="optional running loopback gateway")
    parser.add_argument("--cohort", help="operator-selected run key for one scoring configuration")
    parser.add_argument(
        "--wait-seconds", type=int, default=900, choices=range(1, 1801), metavar="1..1800"
    )
    args = parser.parse_args()
    if not os.environ.get("IDEAXIS_PROFILE_DATABASE_URL"):
        parser.exit(2, "Capture unavailable: IDEAXIS_PROFILE_DATABASE_URL is unset.\n")
    try:
        cases = GoldenCases.model_validate_json(args.cases.read_bytes())
        if cases.dataset_id != "golden-v1" or any(
            sum(case.split == split for case in cases.cases) != 12
            for split in ("tuning", "holdout")
        ):
            raise ValueError("expected the frozen 12/12 golden set")
        if args.record_gateway:
            if not args.cohort:
                raise ValueError("a recording cohort key is required")
            mapping = record_at_gateway(
                args.record_gateway, cases, args.owner, args.mapping, args.cohort, args.wait_seconds
            )
        else:
            mapping = json.loads(read_json(args.mapping))
        if not isinstance(mapping, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in mapping.items()
        ):
            raise ValueError("case mapping must contain string IDs")
        result = export(cases, mapping, args.owner, args.scoring_kind, args.output)
    except Exception:
        parser.exit(
            2,
            "Capture unavailable: check input, owner, model provenance and protected output.\n",
        )
    raise SystemExit(result)


if __name__ == "__main__":
    main()
