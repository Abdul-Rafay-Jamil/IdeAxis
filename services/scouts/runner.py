"""Deterministic scout workflow: request pages through M5, normalize, deliver to a sink.

The loop stops at the record budget, at the first page older than the incremental cursor, when
a page comes back empty, or when M5 reports a rate limit or quota. Every stop is recorded.
"""

import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

import httpx2

from services.scouts.adapters import Cursor, Scout
from shared.attempt_headers import reported_attempts
from shared.internal import HEADER
from shared.schemas.kb import (
    FetchRequest,
    FetchResponse,
    IngestionReport,
    IngestRequest,
    ScoutRecord,
    ScoutRunReport,
)
from shared.schemas.runs import DownstreamAttempt

STOP_CODES = {"rate_limited", "quota_exhausted", "robots_disallowed", "destination_blocked"}


class ToolError(Exception):
    def __init__(self, code: str, attempts: list[DownstreamAttempt] | None = None) -> None:
        self.attempts = attempts or []
        super().__init__(code)
        self.code = code


class ToolClient(Protocol):
    async def fetch(self, request: FetchRequest) -> FetchResponse: ...


class RecordSink(Protocol):
    async def deliver(
        self, records: Sequence[ScoutRecord], trigger: str
    ) -> IngestionReport | None: ...


class HttpToolClient:
    """Calls M5 over the internal network. Used by the deployed scout service and CronJobs."""

    def __init__(self, client: httpx2.AsyncClient, token: str) -> None:
        self._client = client
        self._headers = {HEADER: token, "Content-Type": "application/json"}

    async def fetch(self, request: FetchRequest) -> FetchResponse:
        try:
            response = await self._client.post(
                "/internal/fetch", content=request.model_dump_json(), headers=self._headers
            )
        except httpx2.HTTPError as exc:
            raise ToolError("tools_unavailable") from exc
        if response.status_code != 200:
            try:
                code = str(response.json()["error"]["code"])
            except (ValueError, KeyError, TypeError):
                code = f"tools_status_{response.status_code}"
            raise ToolError(code, reported_attempts(response.headers))
        return FetchResponse.model_validate_json(response.content)


class InProcessToolClient:
    """Runs the M5 fetcher in this process. For one-off provisioning collection only."""

    def __init__(self, fetch: Callable[[FetchRequest], Awaitable[FetchResponse]]) -> None:
        self._fetch = fetch

    async def fetch(self, request: FetchRequest) -> FetchResponse:
        from services.tools.fetcher import FetchError

        try:
            return await self._fetch(request)
        except FetchError as exc:
            raise ToolError(exc.code, exc.attempts) from exc


class HttpKbSink:
    """Delivers normalized records to M6's ingestion endpoint in bounded batches."""

    def __init__(self, client: httpx2.AsyncClient, token: str, batch: int = 200) -> None:
        self._client = client
        self._headers = {HEADER: token, "Content-Type": "application/json"}
        self._batch = batch

    async def deliver(self, records: Sequence[ScoutRecord], trigger: str) -> IngestionReport | None:
        reports = []
        for start in range(0, len(records), self._batch):
            body = IngestRequest(
                records=list(records[start : start + self._batch]),
                trigger="on_demand" if trigger == "on_demand" else "scheduled",
            )
            response = await self._client.post(
                "/internal/ingest", content=body.model_dump_json(), headers=self._headers
            )
            if response.status_code != 200:
                raise ToolError(f"kb_status_{response.status_code}")
            reports.append(IngestionReport.model_validate_json(response.content))
        return merge_reports(reports)


class JsonlSink:
    """Appends records to a JSON Lines file (raw collection before snapshot ingestion)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    async def deliver(self, records: Sequence[ScoutRecord], trigger: str) -> IngestionReport | None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            for record in records:
                handle.write(record.model_dump_json() + "\n")
        return None


def merge_reports(reports: Sequence[IngestionReport]) -> IngestionReport | None:
    if not reports:
        return None
    first = reports[0]
    return IngestionReport(
        run_id=first.run_id,
        received=sum(r.received for r in reports),
        rejected=sum(r.rejected for r in reports),
        duplicates=sum(r.duplicates for r in reports),
        cards_added=sum(r.cards_added for r in reports),
        cards_updated=sum(r.cards_updated for r in reports),
        sources_added=sum(r.sources_added for r in reports),
        chunks_written=sum(r.chunks_written for r in reports),
        embedding_model=first.embedding_model,
    )


async def run_scout(
    scout: Scout,
    tools: ToolClient,
    sink: RecordSink,
    *,
    cursor: Cursor | None = None,
    max_records: int = 100,
    trigger: Literal["scheduled", "on_demand"] = "scheduled",
    page_limit: int | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> ScoutRunReport:
    cursor = cursor or Cursor()
    started = now()
    requests = fetched = rejected = 0
    errors: list[str] = []
    attempts: list[DownstreamAttempt] = []
    records: dict[str, ScoutRecord] = {}  # keyed by source id: repeated pages never inflate
    for request in scout.requests(cursor):
        if len(records) >= max_records or (page_limit is not None and requests >= page_limit):
            break
        requests += 1
        try:
            if page_limit is not None:
                request = request.model_copy(update={"max_attempts": 1})
            response = await tools.fetch(request)
            if trigger == "on_demand":
                attempts.extend(response.attempts)
            items = scout.items(response.data)
        except ToolError as exc:
            if trigger == "on_demand":
                attempts.extend(exc.attempts)
            errors.append(f"{request.endpoint}: {exc.code}")
            if exc.code in STOP_CODES or exc.code == "tools_unavailable":
                break
            continue
        except ValueError:
            errors.append(f"{request.endpoint}: malformed_payload")
            continue
        if not items:
            break
        fetched += len(items)
        reached_cursor = False
        for item in items:
            record = scout.normalize(item, response.fetched_at)
            if record is None:
                rejected += 1
                continue
            if scout.older_than_cursor(record, cursor):
                reached_cursor = True
                continue
            records.setdefault(record.source_record_id, record)
            if len(records) >= max_records:
                break
        if reached_cursor:
            break
    collected = list(records.values())
    ingestion = None
    if collected:
        try:
            ingestion = await sink.deliver(collected, trigger)
        except (ToolError, httpx2.HTTPError) as exc:
            errors.append(f"ingest: {getattr(exc, 'code', type(exc).__name__)}")
    return ScoutRunReport(
        source=scout.source,
        trigger=trigger,
        started_at=started,
        finished_at=now(),
        requests=requests,
        fetched=fetched,
        normalized=len(collected),
        rejected=rejected,
        errors=errors[:50],
        ingestion=ingestion,
        page_attempts=attempts,
    )


def report_json(report: ScoutRunReport) -> str:
    return json.dumps(report.model_dump(mode="json"), indent=2)
