"""Discover HTTP contracts, orchestration, approval, failure and persistence."""

import asyncio
import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from scripts.smoke_discover import COUNTER_EXCERPT, fixture_kb
from services.analyst.main import create_app as analyst_app
from services.analyst.settings import AnalystSettings
from services.critic.main import CriticSettings
from services.critic.main import create_app as critic_app
from services.ideation.main import create_app as ideation_app
from services.ideation.settings import IdeationSettings
from services.model.main import create_app as model_app
from services.model.settings import ModelSettings
from services.orchestrator.discovery import rank_key
from services.orchestrator.kb_provider import M6EvidenceProvider
from services.orchestrator.scoring_client import m9_agents
from services.orchestrator.verdict_client import HttpVerdictClient
from services.scorers.main import HttpModelClient
from services.scorers.main import create_app as scorers_app
from services.scorers.settings import ScorerSettings
from services.verdict.main import create_app as verdict_app
from services.verdict.rules import VerdictSettings
from shared.internal import HEADER
from shared.schemas.discovery import DiscoveryResult
from shared.schemas.inference import ModelScoreRequest, ModelScoreResponse
from shared.schemas.scoring import ScoringRequest
from shared.schemas.verdict import Dimension
from tests.conftest import INTERNAL_TOKEN, Harness

SECRET = SecretStr(INTERNAL_TOKEN)


class SplitCitationModel(HttpModelClient):
    """Give one dimension a distinct citation while retaining the real inference API."""

    async def score(self, request: ModelScoreRequest) -> ModelScoreResponse:
        start = 0 if request.dimension == Dimension.COMPETITION else 1
        selected = request.evidence[start : start + 1] or request.evidence[:1]
        return await super().score(request.model_copy(update={"evidence": selected}))


@pytest.fixture
def setup_discovery(make_harness: Callable[..., Harness]) -> Iterator[Callable[..., Harness]]:
    with ExitStack() as stack:

        def setup(
            *,
            empty: bool = False,
            fault: str = "",
            withdrawn: set[str] | None = None,
            requests: list[ScoringRequest] | None = None,
            with_critic: bool = False,
            **settings: Any,
        ) -> Harness:
            kb = fixture_kb(INTERNAL_TOKEN, empty=empty, challenge=with_critic)
            kb_client = stack.enter_context(TestClient(kb))
            model = model_app(ModelSettings(internal_token=SECRET, provider="fixture"))
            model_http = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=model), base_url="http://model"
            )
            m9 = scorers_app(
                ScorerSettings(internal_token=SECRET),
                model=SplitCitationModel(model_http, INTERNAL_TOKEN)
                if withdrawn is not None
                else HttpModelClient(model_http, INTERNAL_TOKEN),
            )
            hosts: dict[str, FastAPI] = {
                "kb": kb,
                "analyst": analyst_app(AnalystSettings(internal_token=SECRET), kb_client=kb_client),
                "ideation": ideation_app(IdeationSettings(internal_token=SECRET)),
                "scorers": m9,
            }
            attempts = 0

            async def send(request: httpx2.Request) -> httpx2.Response:
                nonlocal attempts
                if request.url.path == "/internal/score" and requests is not None:
                    requests.append(ScoringRequest.model_validate_json(await request.aread()))
                if request.url.path == "/internal/analyze":
                    attempts += 1
                    if fault == "retry" and attempts == 1:
                        return httpx2.Response(503)
                    if fault == "unavailable":
                        return httpx2.Response(503)
                    if fault == "deadline":
                        await asyncio.sleep(5)
                if fault == "missing" and request.url.path == "/internal/evidence-batch":
                    return httpx2.Response(200, json={"schema_version": 1, "items": []})
                transport = httpx2.ASGITransport(app=hosts[request.url.host])
                response = await transport.handle_async_request(request)
                if withdrawn and request.url.path == "/internal/evidence-batch":
                    batch = json.loads(await response.aread())
                    batch["items"] = [
                        entry for entry in batch["items"] if entry["evidence_id"] not in withdrawn
                    ]
                    return httpx2.Response(200, json=batch)
                if fault == "open_objection" and request.url.path == "/internal/ideate":
                    raw = json.loads(await response.aread())
                    for item in raw["survivors"]:
                        item["objections"].append(
                            {
                                "objection_id": "open",
                                "idea_id": item["idea"]["idea_id"],
                                "severity": "serious",
                                "kind": "saturation",
                                "round": 1,
                                "text": "The entire niche is saturated.",
                                "evidence_ids": item["idea"]["evidence_ids"],
                            }
                        )
                        item["open_objection_ids"].append("open")
                    return httpx2.Response(200, json=raw)
                if fault == "defeated" and request.url.path == "/internal/ideate":
                    raw = json.loads(await response.aread())
                    for item in raw["survivors"]:
                        idea = item["idea"]
                        objection_id = f"obj-{idea['idea_id']}"
                        item.update(
                            {
                                "status": "dropped",
                                "dropped_because": "Cited fatal objection.",
                                "objections": [
                                    {
                                        "objection_id": objection_id,
                                        "idea_id": idea["idea_id"],
                                        "severity": "fatal",
                                        "round": 1,
                                        "text": "Similar product exists.",
                                        "evidence_ids": idea["evidence_ids"],
                                    }
                                ],
                                "open_objection_ids": [objection_id],
                                "rebuttals": [],
                            }
                        )
                    raw["dropped"].extend(raw["survivors"])
                    raw["survivors"] = []
                    return httpx2.Response(200, json=raw)
                return response

            client = httpx2.AsyncClient(transport=httpx2.MockTransport(send))
            kb_http = httpx2.AsyncClient(transport=httpx2.MockTransport(send), base_url="http://kb")
            stack.callback(lambda: asyncio.run(kb_http.aclose()))
            scorer = httpx2.AsyncClient(
                transport=httpx2.MockTransport(send), base_url="http://scorers"
            )
            stack.callback(lambda: asyncio.run(client.aclose()))
            stack.callback(lambda: asyncio.run(scorer.aclose()))
            stack.callback(lambda: asyncio.run(model_http.aclose()))
            if with_critic:
                hosts["critic"] = critic_app(CriticSettings(internal_token=SECRET), kb=kb_http)
                critic_http = httpx2.AsyncClient(
                    transport=httpx2.MockTransport(send), base_url="http://critic"
                )
                verdict_http = httpx2.AsyncClient(
                    transport=httpx2.ASGITransport(
                        app=verdict_app(VerdictSettings(internal_token=SECRET))
                    ),
                    base_url="http://verdict",
                    headers={HEADER: INTERNAL_TOKEN},
                )
                stack.callback(lambda: asyncio.run(critic_http.aclose()))
                stack.callback(lambda: asyncio.run(verdict_http.aclose()))
                settings.update(
                    critic_http=critic_http,
                    verdict_client=HttpVerdictClient(verdict_http),
                    evidence=M6EvidenceProvider(client, INTERNAL_TOKEN, base_url="http://kb:8000"),
                    evidence_mode="live",
                    scoring_mode="model",
                )
            return make_harness(
                discovery_http=client,
                agents=m9_agents(scorer, INTERNAL_TOKEN),
                scorer_provider="m9",
                evidence_provider="m6",
                rubrics_version="rubrics@v2",
                **settings,
            )

        yield setup


def test_discover_approval_history_and_retry(setup_discovery: Callable[..., Harness]) -> None:
    harness = setup_discovery(fault="retry")
    user = harness.with_profile()
    intruder = harness.with_profile("other@example.com")
    headers = {**user, "Idempotency-Key": "discover-test"}
    submission = harness.client.post("/discover", headers=headers, json={"max_ideas": 3})
    assert submission.status_code == 202
    result = submission.json()
    assert result["status"] == "waiting_for_approval"
    run_id = result["run_id"]
    path = f"/runs/{run_id}"
    assert harness.client.post("/discover", headers=headers, json={"max_ideas": 3}).json() == result
    assert harness.client.post("/discover", headers=headers, json={}).status_code == 409
    assert harness.client.get(path + "/traces", headers=intruder).status_code == 404
    assert (
        harness.client.post(path + "/approve", headers=intruder, json={"approve": True}).status_code
        == 404
    )
    assert harness.client.get(path + "/traces", headers=user).json()["items"] == []
    harness.client.put(
        "/profile",
        headers=user,
        json={
            "skills": ["Rust"],
            "hours_per_week": 2,
            "weeks_available": 4,
            "team_size": 1,
            "compute": "laptop",
            "goal": "portfolio",
            "interests": [],
        },
    ).raise_for_status()
    harness.client.post(path + "/approve", headers=user, json={"approve": True}).raise_for_status()
    run = harness.wait(user, run_id, timeout=60)
    assert run["status"] == "succeeded", run
    assert run["profile_version"] == 1
    discovery = DiscoveryResult.model_validate(run["discovery"])
    assert discovery.outcome == "ranked"
    assert len(discovery.ranked_ideas) >= 2
    assert discovery.ranked_ideas == sorted(discovery.ranked_ideas, key=rank_key)
    for ranked in discovery.ranked_ideas:
        versions = harness.client.get(f"/ideas/{ranked.idea_id}/versions", headers=user).json()
        assert versions["idea"]["source"] == "generated"
        assert versions["versions"][0]["verdict"]["run_id"] == run_id
        assert discovery.validation_evidence[ranked.idea_id]
    traces = harness.client.get(path + "/traces", headers=user).json()["items"]
    assert next(item for item in traces if item["agent"] == "m7_analysis")["retries"] == 1
    assert all(trace["cost_usd"] == 0 for trace in traces)
    ops_trace = harness.client.get(path + "/trace", headers=user).raise_for_status().json()
    assert ops_trace["run"]["workflow"] == "discover"
    assert ops_trace["run"]["idea_id"] is None
    assert any(step["operation"] == "m7_analysis" for step in ops_trace["items"])
    stream = harness.client.get(path + "/events", headers=user).text
    assert "Discovery approved" in stream and "Discovery finished" in stream
    assert (
        harness.client.post(path + "/approve", headers=user, json={"approve": False}).status_code
        == 409
    )


@pytest.mark.parametrize(
    ("fault", "outcome"),
    [
        ("empty", "insufficient_evidence"),
        ("missing", "insufficient_evidence"),
        ("defeated", "all_defeated"),
    ],
)
def test_discover_finishes_without_ideas(
    setup_discovery: Callable[..., Harness],
    fault: str,
    outcome: str,
) -> None:
    harness = setup_discovery(fault=fault, empty=fault == "empty")
    user = harness.with_profile()
    accepted = harness.client.post("/discover", headers=user, json={}).json()
    run = harness.wait(user, accepted["run_id"], timeout=45)
    assert run["status"] == "succeeded", run
    assert run["discovery"]["outcome"] == outcome
    assert run["ranked_ideas"] == []
    if fault == "defeated":
        assert run["discovery"]["debate"]["dropped"]
    assert harness.client.get("/ideas", headers=user).json()["items"] == []


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("unavailable", "m7_analysis_unavailable"),
        ("deadline", "discovery_timeout"),
    ],
)
def test_discover_failure_is_terminal(
    setup_discovery: Callable[..., Harness],
    fault: str,
    error: str,
) -> None:
    timeout = 0.5 if fault == "deadline" else 15
    harness = setup_discovery(fault=fault, discover_timeout_seconds=timeout)
    user = harness.with_profile()
    accepted = harness.client.post("/discover", headers=user, json={}).json()
    run = harness.wait(user, accepted["run_id"])
    assert (run["status"], run["error"], run["discovery"]) == ("failed", error, None)


def test_decline_and_missing_profile(setup_discovery: Callable[..., Harness]) -> None:
    harness = setup_discovery()
    user = harness.register()
    assert harness.client.post("/discover", headers=user, json={}).status_code == 409
    other = harness.with_profile("profiled@example.com")
    assert harness.client.post("/discover", headers=other, json={"max_ideas": 5}).status_code == 422
    accepted = harness.client.post("/discover", headers=other, json={"max_ideas": 4}).json()
    response = harness.client.post(
        f"/runs/{accepted['run_id']}/approve",
        headers=other,
        json={"approve": False},
    ).raise_for_status()
    assert response.json()["status"] == "cancelled"
    traces = harness.runs.traces(accepted["run_id"])
    assert [trace.operation for trace in traces] == ["discovery_declined"]
    assert traces[0].calls is None and traces[0].model_calls is None


def test_m6_catalog_and_citation_boundary() -> None:
    with TestClient(fixture_kb(INTERNAL_TOKEN)) as client:
        path = "/internal/analysis-cards"
        assert client.get(path).status_code == 401
        headers = {HEADER: INTERNAL_TOKEN}
        cards = client.get(path, headers=headers).raise_for_status().json()["cards"]
        assert len(cards) == 15
        assert all(card["mentions"] == ["2026-11-12"] for card in cards)
        first = cards[0]["evidence_id"]
        endpoint = "/internal/evidence-batch"
        items = client.post(endpoint, headers=headers, json={"ids": [first, first, "absent#c0"]})
        assert [item["evidence_id"] for item in items.raise_for_status().json()["items"]] == [first]
        assert client.post(endpoint, headers=headers, json={"ids": [first] * 61}).status_code == 422


def test_discovery_result_rejects_unmatched_evidence() -> None:
    with pytest.raises(ValidationError, match="must match the surviving ideas"):
        DiscoveryResult.model_validate(
            {
                "outcome": "insufficient_evidence",
                "analysis": {
                    "generated_at": "2026-12-05T12:00:00Z",
                    "snapshot_id": "live:fixture",
                    "method": "fixture",
                    "as_of": None,
                    "cards_considered": 0,
                    "cards_unclustered": 0,
                    "niches": [],
                    "gaps": [],
                },
                "validation_evidence": {"orphan": []},
            }
        )


STUDY_IDEA = "Study flashcard scheduling for education and revision"


def test_challenge_adjusts_once_and_preserves_history(
    setup_discovery: Callable[..., Harness],
) -> None:
    requests: list[ScoringRequest] = []
    harness = setup_discovery(with_critic=True, requests=requests)
    user = harness.with_profile()
    baseline = harness.submit(user, STUDY_IDEA)
    base = harness.wait(user, baseline["run_id"], timeout=45)
    assert base["status"] == "succeeded", base["error"]
    replay = harness.client.get(f"/runs/{base['run_id']}/replay", headers=user).raise_for_status()
    assert replay.json()["state"] == "ready"
    citations = list(
        dict.fromkeys(
            item["evidence_id"]
            for report in base["reviews"]
            for item in report["evidence"]
            if COUNTER_EXCERPT in item["quote"]
        )
    )
    assert len(citations) >= 2
    path = f"/ideas/{base['idea_id']}/challenge"
    action = {
        "base_run_id": base["run_id"],
        "version": 1,
        "dimension": "competition",
        "kind": "counterevidence",
        "excerpt": COUNTER_EXCERPT,
        "evidence_ids": citations[:1],
    }
    other = harness.with_profile("other@example.com")
    assert harness.client.post(path, headers=other, json=action).status_code == 404
    requests.clear()
    keyed = {**user, "Idempotency-Key": "challenge-01"}
    queued = harness.client.post(path, headers=keyed, json=action).raise_for_status().json()
    result = harness.wait(user, queued["run_id"], timeout=45)
    assert result["status"] == "succeeded", result["error"]
    assert result["idea_version"] == 2 and result["challenge"]["disposition"] == "accepted"
    original_detail = (
        harness.client.get(f"/runs/{base['run_id']}/evaluations/{base['idea_id']}", headers=user)
        .raise_for_status()
        .json()
    )
    assert original_detail["version"]["version"] == 1
    assert original_detail["verdict"] == base["verdict"]
    revised_detail = (
        harness.client.get(f"/runs/{result['run_id']}/evaluations/{base['idea_id']}", headers=user)
        .raise_for_status()
        .json()
    )
    assert revised_detail["version"]["version"] == 2
    assert revised_detail["verdict"] == result["verdict"]
    adjustments = result["challenge"]["adjustments"]
    assert len(adjustments) == 1
    assert adjustments[0]["adjusted_score"] == pytest.approx(adjustments[0]["original_score"] - 0.5)
    assert adjustments[0]["adjusted_confidence"] == pytest.approx(
        adjustments[0]["original_confidence"] - 0.1
    )
    assert requests == []
    retry = harness.client.post(path, headers=keyed, json=action).raise_for_status().json()
    assert retry["run_id"] == queued["run_id"]
    assert harness.client.post(path, headers=user, json=action).status_code == 409
    action.update({"base_run_id": result["run_id"], "version": 2})
    queued = harness.client.post(path, headers=user, json=action).raise_for_status().json()
    duplicate = harness.wait(user, queued["run_id"], timeout=45)
    assert duplicate["challenge"]["disposition"] == "rejected"
    assert "reuses" in duplicate["challenge"]["review"]["findings"][0]["reason"]
    action["evidence_ids"] = citations[1:2]
    next_run = harness.client.post(path, headers=user, json=action).raise_for_status().json()
    cumulative = harness.wait(user, next_run["run_id"], timeout=45)
    assert cumulative["status"] == "succeeded", cumulative["error"]
    final = cumulative["challenge"]["adjustments"][0]
    assert len(final["accepted_objections"]) == 2
    assert final["original_score"] == adjustments[0]["original_score"]
    assert final["adjusted_score"] == pytest.approx(final["original_score"] - 1.0)
    assert final["adjusted_confidence"] == pytest.approx(final["original_confidence"] - 0.2)
    versions = (
        harness.client.get(
            f"/ideas/{base['idea_id']}/versions",
            headers=user,
        )
        .raise_for_status()
        .json()["versions"]
    )
    assert [entry["version"]["version"] for entry in versions] == [1, 2, 3]
    assert versions[0]["verdict"] == base["verdict"]
    assert versions[1]["verdict"] == result["verdict"]
    events = harness.client.get(f"/runs/{result['run_id']}/events", headers=user).text
    assert "Challenge accepted." in events
    assert {trace.agent for trace in harness.runs.traces(result["run_id"])} == {
        "critic",
        "verdict_engine",
    }


def test_challenge_reruns_only_dimension_with_withdrawn_evidence(
    setup_discovery: Callable[..., Harness],
) -> None:
    withdrawn: set[str] = set()
    requests: list[ScoringRequest] = []
    harness = setup_discovery(with_critic=True, withdrawn=withdrawn, requests=requests)
    user = harness.with_profile()
    baseline = harness.submit(user, STUDY_IDEA)
    base = harness.wait(user, baseline["run_id"], timeout=45)
    assert base["status"] == "succeeded", base["error"]
    original = {row["dimension"]: row for row in base["verdict"]["scores"]}
    withdrawn.update(original["competition"]["evidence_ids"])
    assert all(
        not withdrawn.intersection(row["evidence_ids"])
        for name, row in original.items()
        if name != "competition"
    )
    requests.clear()
    queued = (
        harness.client.post(
            f"/ideas/{base['idea_id']}/challenge",
            headers=user,
            json={"base_run_id": base["run_id"], "version": 1, "dimension": "competition"},
        )
        .raise_for_status()
        .json()
    )
    revised = harness.wait(user, queued["run_id"], timeout=45)
    assert revised["status"] == "succeeded", revised["error"]
    assert revised["challenge"]["disposition"] == "accepted"
    assert revised["challenge"]["rerun_dimensions"] == ["competition"]
    assert revised["challenge"]["adjustments"] == []
    assert len(requests) == 1 and requests[0].dimensions == [Dimension.COMPETITION]
    assert requests[0].selective and requests[0].local_only
    detail = (
        harness.client.get(f"/runs/{revised['run_id']}/evaluations/{base['idea_id']}", headers=user)
        .raise_for_status()
        .json()
    )
    assert {item["evidence_id"] for item in detail["withdrawn_evidence"]} == withdrawn
    current = {row["dimension"]: row for row in revised["verdict"]["scores"]}
    assert all(current[key] == value for key, value in original.items() if key != "competition")


def test_discover_records_open_m8_objection_review(setup_discovery: Callable[..., Harness]) -> None:
    harness = setup_discovery(with_critic=True, fault="open_objection")
    user = harness.with_profile()
    run_id = (
        harness.client.post("/discover", headers=user, json={}).raise_for_status().json()["run_id"]
    )
    run = harness.wait(user, run_id)
    assert run["status"] == "succeeded", run["error"]
    idea_id = run["ranked_ideas"][0]["idea_id"]
    version = (
        harness.client.get(f"/ideas/{idea_id}/versions", headers=user)
        .raise_for_status()
        .json()["versions"][0]
    )
    finding = next(
        row for row in version["reviews"][0]["findings"] if row["item_id"] == "debate-open"
    )
    assert finding["disposition"] == "rejected"
