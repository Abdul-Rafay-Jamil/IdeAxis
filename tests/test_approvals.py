"""Durable approvals, ownership and admission against the offline SQL store."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from services.orchestrator.container import build_orchestrator_container
from services.orchestrator.fixtures import FixtureEvidenceProvider
from services.profile.cache import InMemoryCache
from services.profile.models import RunControlRow
from shared.schemas.approvals import ApprovalDecision, ApprovalView, StartRun, UnitsBudget
from shared.schemas.scoring import EvidenceQuery, EvidenceResult
from tests.conftest import Harness, real_verdict_client
from tests.test_workflow import Make


def pending(harness: Harness, headers: dict[str, str]) -> tuple[str, ApprovalView]:
    run_id = harness.submit(headers, "private approval test payload")["run_id"]
    import time

    for _ in range(300):
        response = harness.client.get(f"/runs/{run_id}/approval", headers=headers)
        assert response.status_code == 200
        approval = response.json()["approval"]
        if approval:
            return run_id, ApprovalView.model_validate(approval)
        time.sleep(0.01)
    raise AssertionError("durable request not created")


def test_public_approval_owner_redaction_and_idempotent_resume(make_harness: Make) -> None:
    harness = make_harness(approval_actions={"evidence_retrieval"})
    owner = harness.with_profile("owner@example.test")
    foreign = harness.with_profile("foreign@example.test")
    run_id, request = pending(harness, owner)
    path = f"/runs/{run_id}/approval"
    decision = f"{path}/{request.id}"
    assert harness.client.get(path).status_code == 401
    assert harness.client.get(path, headers=foreign).status_code == 404
    assert (
        harness.client.post(decision, headers=foreign, json={"decision": "approve"}).status_code
        == 404
    )
    assert request.status == "pending" and request.plan.estimate.cost_microusd == 0
    assert not any(t.operation == "retrieve_evidence" for t in harness.runs.traces(run_id))
    for _ in range(3):
        result = harness.client.post(decision, headers=owner, json={"decision": "approve"})
        assert result.status_code == 200
    assert harness.wait(owner, run_id)["status"] == "succeeded"
    traces = harness.runs.traces(run_id)
    assert sum(t.operation == "retrieve_evidence" for t in traces) == 1
    assert sum(t.operation == "validate_started" for t in traces) == 1
    assert "private approval test payload" not in str([t.model_dump_json() for t in traces])
    events = [e for e in harness.runs.events_after(run_id, 0) if e.kind == "approval"]
    assert [e.message for e in events] == [
        "approval_required",
        "approval_approved",
        "approval_consumed",
    ]
    assert {e.action_id for e in events} == {request.id}
    assert (
        harness.client.post(decision, headers=owner, json={"decision": "decline"}).status_code
        == 409
    )


def test_decline_and_expiration_terminate_without_dispatch(make_harness: Make) -> None:
    harness = make_harness(approval_actions={"evidence_retrieval"})
    owner = harness.with_profile()
    for decision, status in (("decline", 200), ("approve", 409)):
        run_id, approval = pending(harness, owner)
        if decision == "approve":
            with harness.sessions.begin() as session:
                data = session.get(RunControlRow, run_id)
                assert data and data.approval
                expired = datetime.now(UTC) - timedelta(seconds=1)
                data.approval = approval.model_copy(update={"expires_at": expired}).model_dump(
                    mode="json"
                )
                data.approval_expiry = expired
        path = f"/runs/{run_id}/approval/{approval.id}"
        response = harness.client.post(path, headers=owner, json={"decision": decision})
        assert response.status_code == status
        expected = "approval_declined" if decision == "decline" else "approval_expired"
        assert harness.wait(owner, run_id)["error"] == expected
        assert not any(t.operation == "retrieve_evidence" for t in harness.runs.traces(run_id))


class CountingEvidence(FixtureEvidenceProvider):
    page_allowance = 1

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def retrieve(self, query: EvidenceQuery) -> EvidenceResult:
        self.calls += 1
        return await super().retrieve(query)


def test_restarted_worker_resumes_approved_checkpoint_and_never_reclaims_running(
    make_harness: Make,
) -> None:
    evidence = CountingEvidence()
    harness = make_harness(evidence=evidence, max_run_pages=1, retry_attempts=2)
    owner = harness.with_profile()
    run_id, request = pending(harness, owner)
    assert evidence.calls == 0 and request.plan.increase.pages == 1
    run = harness.runs.get(run_id)
    assert run
    # Commit the owner's decision without an immediate gateway dispatch.
    harness.runs.decide_approval(
        run_id, run.user_id, request.id, ApprovalDecision(decision="approve")
    )
    assert harness.runs.recover_approvals() == [run_id]
    restarted = build_orchestrator_container(
        harness.orch.settings,
        store=harness.orch.store,
        cache=InMemoryCache(),
        verdict_client=real_verdict_client(),
        evidence=evidence,
    )
    asyncio.run(restarted.workflow.execute(run_id))
    asyncio.run(restarted.workflow.execute(run_id))
    assert harness.wait(owner, run_id)["status"] == "succeeded" and evidence.calls == 1
    assert harness.runs.recover_approvals() == []
    with harness.sessions() as session:
        control = session.get(RunControlRow, run_id)
        assert control and control.reserved["pages"] == 1 and control.approval_status == "consumed"


def test_parallel_sql_admission_and_abandoned_claim_are_safe(make_harness: Make) -> None:
    harness = make_harness()
    owner = harness.with_profile()
    user_id = harness.profile.accounts.authenticate(owner["Authorization"].split()[1])
    from shared.schemas.api import ValidateRequest

    run = harness.profile.validation.submit(
        user_id, ValidateRequest(idea_text="reserved work"), None
    ).run
    caps = UnitsBudget(
        input_tokens=20, completion_tokens=6, model_calls=2, calls=2, cost_microusd=10
    )
    claim = StartRun(limits=caps, config_version="fixture@v1")
    assert harness.runs.claim_run(run.id, claim).started

    def reserve(_: int) -> bool:
        return harness.runs.reserve_budget(
            run.id,
            UnitsBudget(
                input_tokens=10, completion_tokens=3, model_calls=1, calls=1, cost_microusd=5
            ),
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(reserve, range(8))) == 2
    with harness.sessions() as session:
        stored = session.scalar(select(RunControlRow).where(RunControlRow.run_id == run.id))
        assert stored and UnitsBudget.model_validate(stored.reserved) == caps
    assert not harness.runs.claim_run(run.id, claim).started
    assert harness.runs.finish_failed(run.id, "interrupted", "Closed after interruption")
    assert not reserve(0)


@pytest.mark.parametrize(
    "setting", ["max_run_input_tokens", "max_run_completion_tokens", "max_run_model_calls"]
)
def test_real_adapter_exhaustion_stops_before_scoring(make_harness: Make, setting: str) -> None:
    from services.orchestrator.fixtures import FixtureValidationAgent, fixture_agents

    class Managed(FixtureValidationAgent):
        budgeted_generation = True
        calls = 0

        async def score(self, request: Any) -> Any:
            self.calls += 1
            return await super().score(request)

    agent = Managed("demand_pain")
    harness = make_harness(
        agents=[agent, *[item for item in fixture_agents() if item.name != agent.name]],
        **{setting: 1},
    )
    result = harness.validate(harness.with_profile(), "No unreserved generation")
    assert (
        result["status"] == "failed" and result["error"] == "budget_exceeded" and agent.calls == 0
    )


def test_approved_checkpoint_rejects_changed_configuration(make_harness: Make) -> None:
    harness = make_harness(approval_actions={"evidence_retrieval"})
    headers = harness.with_profile()
    run_id, request = pending(harness, headers)
    run = harness.runs.get(run_id)
    assert run
    harness.runs.decide_approval(
        run_id, run.user_id, request.id, ApprovalDecision(decision="approve")
    )
    assert not harness.runs.claim_run(
        run_id, StartRun(limits=request.plan.current, config_version="changed@v2")
    ).started
    updated = harness.runs.approval_for(run_id, run.user_id)
    assert updated and updated.status == "invalidated"
    assert harness.wait(headers, run_id)["error"] == "approval_configuration_changed"
    assert not any(t.operation == "retrieve_evidence" for t in harness.runs.traces(run_id))
