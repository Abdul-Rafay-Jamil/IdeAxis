"""Discover HTTP contracts, orchestration, approval, failure and persistence."""

import asyncio
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from scripts.smoke_discover import fixture_kb
from services.analyst.main import create_app as analyst_app
from services.analyst.settings import AnalystSettings
from services.ideation.main import create_app as ideation_app
from services.ideation.settings import IdeationSettings
from services.model.main import create_app as model_app
from services.model.settings import ModelSettings
from services.orchestrator.discovery import rank_key
from services.orchestrator.scoring_client import m9_agents
from services.scorers.main import HttpModelClient
from services.scorers.main import create_app as scorers_app
from services.scorers.settings import ScorerSettings
from shared.internal import HEADER
from shared.schemas.discovery import DiscoveryResult
from tests.conftest import INTERNAL_TOKEN, Harness

SECRET = SecretStr(INTERNAL_TOKEN)


@pytest.fixture
def setup_discovery(make_harness: Callable[..., Harness]) -> Iterator[Callable[..., Harness]]:
    with ExitStack() as stack:

        def setup(
            *,
            empty: bool = False,
            fault: str = "",
            **settings: Any,
        ) -> Harness:
            kb = fixture_kb(INTERNAL_TOKEN, empty=empty)
            kb_client = stack.enter_context(TestClient(kb))
            model = model_app(ModelSettings(internal_token=SECRET, provider="fixture"))
            model_http = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=model), base_url="http://model"
            )
            m9 = scorers_app(
                ScorerSettings(internal_token=SECRET),
                model=HttpModelClient(model_http, INTERNAL_TOKEN),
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
                if fault == "defeated" and request.url.path == "/internal/ideate":
                    import json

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
            scorer = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=m9),
                base_url="http://scorers",
            )
            stack.callback(lambda: asyncio.run(client.aclose()))
            stack.callback(lambda: asyncio.run(scorer.aclose()))
            stack.callback(lambda: asyncio.run(model_http.aclose()))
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
    assert harness.runs.traces(accepted["run_id"]) == []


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
