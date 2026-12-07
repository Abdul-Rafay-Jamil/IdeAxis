"""Workflow behaviour: failures, retries, timeouts, pauses, idempotency and M11 boundaries."""

import asyncio
from collections.abc import Callable, Mapping
from typing import Any

import pytest

from services.orchestrator.fixtures import (
    FixtureEvidenceProvider,
    FixtureValidationAgent,
    fixture_agents,
)
from services.orchestrator.ports import (
    StepBudget,
    TransientError,
    ValidationAgent,
    VerdictRejected,
)
from services.orchestrator.retry import RetryPolicy, call_bounded
from services.orchestrator.workflow import (
    InvalidScorerOutput,
    ValidateWorkflow,
    WorkflowConfig,
    sanitize_evidence,
    validate_agent_response,
)
from services.profile.cache import InMemoryCache
from services.profile.db import create_session_factory
from services.profile.repositories import SqlIdeaRepository, SqlRunRepository
from shared.schemas.ideas import EvidenceItem, StudentProfile
from shared.schemas.runs import RunState
from shared.schemas.scoring import EvidenceQuery, ScoringRequest
from shared.schemas.verdict import Verdict, VerdictRequest
from tests.conftest import Harness, LocalRunStore, real_verdict_client

Make = Callable[..., Harness]


class FlakyAgent:
    """Wraps a fixture agent and raises a transient error for the first ``failures`` calls."""

    def __init__(self, inner: FixtureValidationAgent, failures: int) -> None:
        self.name = inner.name
        self.dimensions = inner.dimensions
        self._inner = inner
        self.failures = failures
        self.calls = 0

    async def score(self, request: ScoringRequest) -> Mapping[str, object]:
        self.calls += 1
        if self.calls <= self.failures:
            raise TransientError("temporary scorer outage")
        return await self._inner.score(request)


class FlakyVerdicts:
    def __init__(self, failures: int, error: Exception | None = None) -> None:
        self.failures = failures
        self.error = error or TransientError("m11 unavailable")
        self.calls = 0
        self.real = real_verdict_client()

    async def evaluate(self, request: VerdictRequest) -> Verdict:
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error
        return await self.real.evaluate(request)


class WrongRunVerdicts:
    def __init__(self) -> None:
        self.real = real_verdict_client()

    async def evaluate(self, request: VerdictRequest) -> Verdict:
        verdict = await self.real.evaluate(request)
        return verdict.model_copy(update={"run_id": "run_someone_else"})


def failed(harness: Harness, text: str) -> dict[str, Any]:
    headers = harness.with_profile()
    run = harness.validate(headers, text)
    assert run["status"] == "failed", run
    assert run["verdict"] is None
    return run


def test_scorer_timeout_fails_the_run_after_bounded_attempts(make_harness: Make) -> None:
    harness = make_harness(scorer_timeout_seconds=0.05, retry_attempts=2)
    run = failed(harness, "Slow scorer [mock:scorer_timeout]")
    assert run["error"] == "scorer_timeout"
    runs = harness.runs
    messages = [e.message for e in runs.events_after(run["run_id"], 0)]
    assert any("Retrying after TimeoutError" in (m or "") for m in messages)
    records = runs.traces(run["run_id"])
    timed_out = [r for r in records if r.operation == "score_dimensions" and r.error]
    assert timed_out
    for trace in timed_out:
        assert trace.outcome == "timed_out" and trace.error_category == "scorer_timeout"
        assert trace.retries == 1 and trace.timed_out_attempts == 2 and trace.calls == 2
    assert records[-1].operation == "validate_finished"
    assert records[-1].outcome == "failed" and records[-1].error_category == "scorer_timeout"


def test_invalid_scorer_output_is_rejected_and_never_reaches_m11(make_harness: Make) -> None:
    verdicts = FlakyVerdicts(0)
    harness = make_harness(verdict_client=verdicts)
    run = failed(harness, "Bad scorer [mock:invalid_scorer]")
    assert run["error"] == "scorer_invalid_output"
    assert verdicts.calls == 0


def test_transient_scorer_error_is_retried_then_succeeds(make_harness: Make) -> None:
    flaky = FlakyAgent(FixtureValidationAgent("demand_pain"), failures=1)
    others = [a for a in fixture_agents() if a.name != "demand_pain"]
    agents: list[ValidationAgent] = [flaky, *others]
    harness = make_harness(agents=agents, retry_attempts=2)
    headers = harness.with_profile()
    run = harness.validate(headers, "Retried scorer")
    assert run["status"] == "succeeded"
    assert flaky.calls == 2
    trace = next(
        step
        for step in harness.runs.traces(run["run_id"])
        if step.operation == "score_dimensions" and step.agent == flaky.name
    )
    assert trace.outcome == "succeeded" and trace.error_category is None
    assert trace.retries == 1 and trace.calls == 2 and trace.timed_out_attempts == 0


def test_persistent_transient_scorer_error_fails_with_unavailable(make_harness: Make) -> None:
    flaky = FlakyAgent(FixtureValidationAgent("demand_pain"), failures=99)
    agents: list[ValidationAgent] = [
        flaky,
        *[a for a in fixture_agents() if a.name != "demand_pain"],
    ]
    harness = make_harness(agents=agents, retry_attempts=3)
    run = failed(harness, "Always failing scorer")
    assert run["error"] == "scorer_unavailable"
    assert flaky.calls == 3


def test_m11_transient_failure_is_retried(make_harness: Make) -> None:
    verdicts = FlakyVerdicts(failures=1)
    harness = make_harness(verdict_client=verdicts)
    headers = harness.with_profile()
    assert harness.validate(headers, "m11 hiccup")["status"] == "succeeded"
    assert verdicts.calls == 2


def test_m11_outage_fails_the_run_without_inventing_a_verdict(make_harness: Make) -> None:
    verdicts = FlakyVerdicts(failures=99)
    harness = make_harness(verdict_client=verdicts, retry_attempts=2)
    run = failed(harness, "m11 down")
    assert run["error"] == "verdict_unavailable"
    assert verdicts.calls == 2
    assert harness.runs.verdict(run["run_id"]) is None  # noqa: SLF001


def test_m11_rejection_is_not_retried(make_harness: Make) -> None:
    verdicts = FlakyVerdicts(failures=99, error=VerdictRejected("422"))
    harness = make_harness(verdict_client=verdicts)
    run = failed(harness, "m11 rejects")
    assert run["error"] == "verdict_rejected" and verdicts.calls == 1


def test_a_verdict_for_another_run_is_refused(make_harness: Make) -> None:
    harness = make_harness(verdict_client=WrongRunVerdicts())
    assert failed(harness, "mismatch")["error"] == "verdict_mismatch"


def test_unknown_mock_scenario_fails_as_evidence_unavailable(harness: Harness) -> None:
    assert failed(harness, "Odd [mock:nonsense]")["error"] == "evidence_unavailable"


def test_exhausted_step_budget_fails_the_run(harness: Harness) -> None:
    harness.orch.workflow._budget = StepBudget(max_steps=2)  # noqa: SLF001
    assert failed(harness, "Budget")["error"] == "budget_exceeded"


def _direct_workflow(harness: Harness, **kwargs: Any) -> tuple[ValidateWorkflow, str]:
    sessions = create_session_factory(harness.engine)
    store = LocalRunStore(SqlRunRepository(sessions), SqlIdeaRepository(sessions))
    headers = harness.with_profile()
    user_id = harness.profile.accounts.authenticate(headers["Authorization"].split()[1])
    submission = harness.profile.validation.submit(user_id, _request("Direct run"), None)
    workflow = ValidateWorkflow(
        store,
        FixtureEvidenceProvider(),
        fixture_agents(),
        real_verdict_client(),
        InMemoryCache(),
        WorkflowConfig(retry=RetryPolicy(backoff_seconds=0)),
        **kwargs,
    )
    return workflow, submission.run.id


def _request(text: str) -> Any:
    from shared.schemas.api import ValidateRequest

    return ValidateRequest(idea_text=text)


def test_duplicate_executions_produce_one_result(harness: Harness) -> None:
    workflow, run_id = _direct_workflow(harness)

    async def run_many() -> None:
        await asyncio.gather(*(workflow.execute(run_id) for _ in range(5)))
        await workflow.execute(run_id)

    asyncio.run(run_many())
    runs = harness.runs
    record = runs.get(run_id)
    assert record is not None and record.status == RunState.SUCCEEDED
    events = runs.events_after(run_id, 0)
    assert sum(e.kind.value == "result" for e in events) == 1
    assert [e.sequence for e in events] == list(range(1, len(events) + 1))


def test_clarification_policy_pauses_in_the_waiting_state(harness: Harness) -> None:
    class Ask:
        def questions(self, idea_text: str, profile: StudentProfile) -> list[str]:
            return ["Who is the primary user?"]

    workflow, run_id = _direct_workflow(harness, clarification=Ask())
    asyncio.run(workflow.execute(run_id))
    record = harness.runs.get(run_id)  # noqa: SLF001
    assert record is not None and record.status == RunState.WAITING_FOR_ANSWER
    assert harness.runs.verdict(run_id) is None  # noqa: SLF001
    assert record.clarification_question == "Who is the primary user?"
    answer = "University students who need to schedule study groups."
    assert not harness.runs.answer_clarification(run_id, "other", answer)
    assert harness.runs.answer_clarification(run_id, record.user_id, answer)
    assert harness.runs.answer_clarification(run_id, record.user_id, answer)
    assert not harness.runs.answer_clarification(run_id, record.user_id, "A contradictory answer")
    asyncio.run(workflow.execute(run_id))
    assert harness.runs.verdict(run_id) is not None
    assert answer not in str(harness.runs.traces(run_id))


def test_approval_gate_pauses_before_any_evidence_call(harness: Harness) -> None:
    class Deny:
        def requires_approval(self, action: str, estimated_cost_usd: float) -> bool:
            return True

    workflow, run_id = _direct_workflow(harness, approvals=Deny())
    asyncio.run(workflow.execute(run_id))
    runs = harness.runs
    record = runs.get(run_id)
    assert record is not None and record.status == RunState.WAITING_FOR_APPROVAL
    assert not any(t.tool == "evidence" for t in runs.traces(run_id))


def test_unexpected_exception_fails_with_a_generic_code(harness: Harness) -> None:
    class Boom:
        name = "boom@v1"
        mode = "mock"

        async def retrieve(self, query: EvidenceQuery) -> Any:
            raise RuntimeError("secret internal detail")

    workflow, run_id = _direct_workflow(harness)
    workflow._evidence = Boom()  # type: ignore[assignment]  # noqa: SLF001
    asyncio.run(workflow.execute(run_id))
    record = harness.runs.get(run_id)  # noqa: SLF001
    assert record is not None and record.status == RunState.FAILED
    assert record.error == "internal_error"


def test_call_bounded_retries_then_raises_last_error() -> None:
    calls = 0

    async def always() -> None:
        nonlocal calls
        calls += 1
        raise TransientError("x")

    with pytest.raises(TransientError):
        asyncio.run(
            call_bounded(
                always,
                RetryPolicy(attempts=3, backoff_seconds=0),
                retry_on=(TransientError,),
            )
        )
    assert calls == 3


def test_call_bounded_does_not_retry_unlisted_errors() -> None:
    calls = 0

    async def broken() -> None:
        nonlocal calls
        calls += 1
        raise ValueError("x")

    with pytest.raises(ValueError):
        asyncio.run(call_bounded(broken, RetryPolicy(), retry_on=(TransientError,)))
    assert calls == 1


def test_retry_policy_rejects_nonsense() -> None:
    with pytest.raises(ValueError):
        RetryPolicy(attempts=0)


def _evidence(
    index: int, *, doc: str | None = None, origin: str | None = None, source: str = "p"
) -> EvidenceItem:
    return EvidenceItem.model_validate(
        {
            "evidence_id": f"c{index}#c0",
            "card_id": f"c{index}",
            "quote": "q",
            "source": source,
            "url": doc or f"https://mock.ideaxis.invalid/{index}",
            "retrieved_at": "2026-01-01T00:00:00Z",
            "independent_source_id": origin or f"o{index}",
        }
    )


def test_sanitize_evidence_drops_duplicates_and_conflicts() -> None:
    first = _evidence(1)
    items = [
        first,
        first.model_copy(),  # same evidence id
        _evidence(2, doc=str(first.url), origin="other"),  # same document, other origin
        _evidence(3, origin="o1", source="different-platform"),  # origin on two platforms
        _evidence(4),
    ]
    kept, dropped = sanitize_evidence(items)
    assert [i.evidence_id for i in kept] == ["c1#c0", "c4#c0"]
    assert dropped == 3
    assert sanitize_evidence([]) == ([], 0)


def test_validate_agent_response_enforces_dimensions_and_citations() -> None:
    agent = FixtureValidationAgent("demand_pain")
    evidence = [_evidence(1)]
    good: dict[str, Any] = {
        "agent": "demand_pain",
        "scores": [
            {
                "dimension": "demand_pain",
                "score": 3,
                "confidence": 0.5,
                "evidence_ids": ["c1#c0"],
                "features": {},
                "reason": "r",
                "rubric_version": "v",
                "model": "m",
            }
        ],
    }
    assert validate_agent_response(agent, good, evidence).agent == "demand_pain"
    first_score: dict[str, Any] = good["scores"][0]
    bad_citation = {**good, "scores": [{**first_score, "evidence_ids": ["zz#c0"]}]}
    wrong_agent = {**good, "agent": "risk"}
    missing_dimension = {"agent": "demand_pain", "scores": []}
    for raw in (bad_citation, wrong_agent, missing_dimension, "not json", {"scores": 3}):
        with pytest.raises(InvalidScorerOutput):
            validate_agent_response(agent, raw, evidence)
