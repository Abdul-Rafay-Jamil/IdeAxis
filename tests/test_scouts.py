"""M4 scouts: normalization, pagination, budgets, failure handling and the on-demand API."""

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from services.scouts.adapters import Cursor, DevtoScout, GitHubScout, HackerNewsScout
from services.scouts.main import ScoutSettings, create_app
from services.scouts.runner import ToolError, run_scout
from shared.schemas.kb import FetchRequest, FetchResponse, IngestionReport, ScoutRecord

NOW = datetime(2026, 12, 1, tzinfo=UTC)
TOKEN = "s" * 40


def hn_hit(
    i: int, points: int = 5, created: int = 1_790_000_000, url: str | None = None
) -> dict[str, Any]:
    return {
        "objectID": str(i),
        "title": f"Show HN: Project {i}",
        "url": url or f"https://project{i}.example.com",
        "points": points,
        "story_text": "",
        "created_at": "2026-11-01T10:00:00Z",
        "created_at_i": created - i,
    }


def gh_item(i: int, **extra: Any) -> dict[str, Any]:
    return {
        "id": i,
        "name": f"repo{i}",
        "html_url": f"https://github.com/owner/repo{i}",
        "homepage": None,
        "description": f"Repository {i} does something useful",
        "topics": ["Education", "CLI tool"],
        "created_at": "2025-03-01T00:00:00Z",
        "stargazers_count": 40,
        "license": {"spdx_id": "MIT"},
        "fork": False,
        "archived": False,
        **extra,
    }


def devto_item(i: int, published: str = "2026-11-20T00:00:00Z") -> dict[str, Any]:
    return {
        "type_of": "article",
        "id": i,
        "title": f"I built thing {i}",
        "description": "A side project about habits",
        "url": f"https://dev.to/someone/thing-{i}",
        "tag_list": ["showdev", "productivity"],
        "published_at": published,
        "public_reactions_count": 3,
    }


class FakeTools:
    def __init__(self, pages: Sequence[object | Exception]) -> None:
        self.pages = list(pages)
        self.requests: list[FetchRequest] = []

    async def fetch(self, request: FetchRequest) -> FetchResponse:
        self.requests.append(request)
        page = self.pages.pop(0) if self.pages else []
        if isinstance(page, Exception):
            raise page
        return FetchResponse(
            source=request.source, endpoint=request.endpoint, status=200,
            fetched_at=NOW, cached=False, sanitized_fields=0, data=page,
        )  # fmt: skip


class ListSink:
    def __init__(self) -> None:
        self.records: list[ScoutRecord] = []

    async def deliver(self, records: Sequence[ScoutRecord], trigger: str) -> IngestionReport | None:
        self.records.extend(records)
        return None


def collect(
    scout: Any, pages: Sequence[object | Exception], **kwargs: Any
) -> tuple[Any, ListSink, FakeTools]:
    tools, sink = FakeTools(pages), ListSink()
    report = asyncio.run(run_scout(scout, tools, sink, **kwargs))
    return report, sink, tools


# --- normalization ----------------------------------------------------------------------------


def test_hacker_news_records_keep_platform_and_project_urls() -> None:
    record = HackerNewsScout().normalize(hn_hit(7, url="https://github.com/a/b"), NOW)
    assert record is not None
    assert record.source_record_id == "hn_7" and record.title == "Project 7"
    assert str(record.url) == "https://news.ycombinator.com/item?id=7"
    assert str(record.project_url) == "https://github.com/a/b"


def test_low_signal_and_malformed_hacker_news_items_are_rejected() -> None:
    scout = HackerNewsScout(min_points=2)
    assert scout.normalize(hn_hit(1, points=1), NOW) is None
    assert scout.normalize({"objectID": "2", "points": 9}, NOW) is None  # no title
    assert scout.normalize("not an object", NOW) is None


def test_github_records_normalize_topics_and_license() -> None:
    record = GitHubScout().normalize(gh_item(3), NOW)
    assert record is not None
    assert record.tags == ["cli-tool", "education"] and record.license == "MIT"
    assert record.score == 40


@pytest.mark.parametrize("extra", [{"fork": True}, {"archived": True}, {"description": None}])
def test_forks_archives_and_undescribed_repositories_are_rejected(extra: dict[str, Any]) -> None:
    assert GitHubScout().normalize(gh_item(1, **extra), NOW) is None


def test_devto_records_normalize() -> None:
    record = DevtoScout().normalize(devto_item(5), NOW)
    assert record is not None and record.source == "devto" and "productivity" in record.tags


# --- workflow ---------------------------------------------------------------------------------


def test_hacker_news_pages_backwards_by_timestamp() -> None:
    pages = [
        {"hits": [hn_hit(i) for i in range(1, 4)]},
        {"hits": [hn_hit(i) for i in range(4, 6)]},
        {"hits": []},
    ]
    report, sink, tools = collect(HackerNewsScout(page_size=3), pages, max_records=50)
    assert report.normalized == 5 and report.requests == 3
    assert tools.requests[1].params["numericFilters"] == f"created_at_i<{1_790_000_000 - 3}"


def test_budget_limits_collected_records() -> None:
    pages = [{"hits": [hn_hit(i) for i in range(1, 11)]}] * 3
    report, sink, _ = collect(HackerNewsScout(), pages, max_records=4)
    assert report.normalized == 4 and len(sink.records) == 4


def test_repeated_items_across_pages_are_not_counted_twice() -> None:
    page = {"hits": [hn_hit(1), hn_hit(2)]}
    report, sink, _ = collect(HackerNewsScout(), [page, page, {"hits": []}], max_records=50)
    assert report.normalized == 2 and report.fetched == 4


def test_rate_limit_stops_the_run_and_is_reported() -> None:
    pages = [{"items": [gh_item(1)]}, ToolError("rate_limited"), {"items": [gh_item(2)]}]
    report, sink, tools = collect(GitHubScout(topics=("a", "b", "c")), pages, max_records=50)
    assert report.normalized == 1 and report.errors == ["search_repositories: rate_limited"]
    assert len(tools.requests) == 2  # stopped instead of hammering the source


def test_malformed_pages_are_skipped_and_counted() -> None:
    pages = [{"unexpected": True}, [devto_item(1)], []]
    report, sink, _ = collect(DevtoScout(tags=("showdev",), pages_per_tag=3), pages, max_records=50)
    assert report.normalized == 1 and "articles: malformed_payload" in report.errors


def test_incremental_run_stops_at_the_cursor() -> None:
    newer, older = devto_item(1, "2026-11-30T00:00:00Z"), devto_item(2, "2026-10-01T00:00:00Z")
    cursor = Cursor(since=datetime(2026, 11, 1, tzinfo=UTC))
    report, sink, tools = collect(
        DevtoScout(tags=("showdev",), pages_per_tag=5), [[newer, older], [devto_item(3)]],
        cursor=cursor, max_records=50,
    )  # fmt: skip
    assert [r.source_record_id for r in sink.records] == ["devto_1"]
    assert len(tools.requests) == 1


def test_on_demand_query_uses_the_search_endpoints() -> None:
    hn = list(HackerNewsScout().requests(Cursor(query="flashcards exam")))
    gh = list(GitHubScout().requests(Cursor(query="flashcards exam")))
    assert [r.endpoint for r in hn] == ["search_show_hn"] and hn[0].params[
        "query"
    ] == "flashcards exam"
    assert str(gh[0].params["q"]).startswith("flashcards exam in:name,description,topics")


# --- on-demand HTTP API -----------------------------------------------------------------------


def scout_api(pages: Sequence[object]) -> tuple[TestClient, ListSink]:
    sink = ListSink()
    app = create_app(
        ScoutSettings(internal_token=TOKEN, on_demand_max_records=2),  # type: ignore[arg-type]
        tools=FakeTools(pages),
        sink=sink,
    )
    return TestClient(app), sink


def test_on_demand_scout_requires_auth_and_caps_the_budget() -> None:
    client, sink = scout_api([{"hits": [hn_hit(i) for i in range(1, 6)]}])
    body = {"source": "hackernews", "query": "habit tracker", "max_records": 100}
    with client:
        assert client.post("/internal/scout/run", json=body).status_code == 401
        response = client.post(
            "/internal/scout/run", json=body, headers={"X-Internal-Token": TOKEN}
        )
    assert response.status_code == 200
    assert response.json()["normalized"] == 2 and response.json()["trigger"] == "on_demand"


def test_query_on_a_source_without_search_is_refused() -> None:
    client, _ = scout_api([])
    with client:
        response = client.post(
            "/internal/scout/run",
            json={"source": "devto", "query": "x"},
            headers={"X-Internal-Token": TOKEN},
        )
    assert response.status_code == 422 and response.json()["error"]["code"] == "query_not_supported"
