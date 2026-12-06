"""Real evidence for M3: retrieval from M6 over the authenticated internal API.

Evidence from this provider is genuine public data. The scorers are still mock fixtures, so a
run that uses it is "real evidence, mock scoring" and M2 labels it that way. Nothing here ever
substitutes fixture evidence: when M6 is unavailable the run fails; when it finds nothing the
run continues with no evidence and M11 returns INSUFFICIENT_EVIDENCE.
"""

import asyncio
import re
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import httpx2
from pydantic import ValidationError

from services.orchestrator.ports import EvidenceUnavailable, TransientError
from shared.internal import HEADER
from shared.schemas.ideas import EvidenceItem
from shared.schemas.kb import ScoutRunReport, ScoutRunRequest, SearchRequest, SearchResponse, Source
from shared.schemas.runs import DownstreamAttempt, TraceModule, TraceOutcome
from shared.schemas.scoring import EvidenceMode, EvidenceQuery, EvidenceResult

PROVIDER = "m6-hybrid-rerank@v1"
QUERY_CHARS = 1000
_WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9+#-]{2,}")
_SKIP = frozenset(
    "the and for with that this from into app apps tool platform students student help helps "
    "using build built make makes their them they your you our who which will can would "
    "should about".split()
)


def keywords(text: str, limit: int = 4) -> str:
    """A short keyword query for scouts, whose search APIs expect a few words, not prose."""
    seen: list[str] = []
    for word in _WORD.findall(text.lower()):
        if word not in _SKIP and word not in seen:
            seen.append(word)
    return " ".join(seen[:limit])


class M6EvidenceProvider:
    mode: EvidenceMode = "live"

    def __init__(
        self,
        kb: httpx2.AsyncClient,
        token: str,
        *,
        scouts: httpx2.AsyncClient | None = None,
        min_items: int = 3,
        scout_sources: Sequence[Source] = ("hackernews", "github"),
        base_url: str = "",
    ) -> None:
        self._kb = kb
        self._search_url = base_url.rstrip("/") + "/internal/search"
        self._scouts = scouts
        self._headers = {HEADER: token, "Content-Type": "application/json"}
        self._min_items = min_items
        self._scout_sources = tuple(scout_sources)
        self.name = f"{PROVIDER}:scout-{'on' if scouts else 'off'}"

    @property
    def page_allowance(self) -> int:
        return len(self._scout_sources) if self._scouts is not None else 0

    async def retrieve(self, query: EvidenceQuery) -> EvidenceResult:
        request = SearchRequest(query=query.idea_text[:QUERY_CHARS], limit=query.max_items)
        attempts: list[DownstreamAttempt] = []
        response = await self._recorded_search(request, attempts)
        pages: int | None = 0
        if (
            len(response.items) < self._min_items
            and self._scouts is not None
            and query.page_limit != 0
        ):
            pages = await self._scout(
                query.idea_text, query.page_limit, attempts
            )  # failures remain non-fatal
            response = await self._recorded_search(request, attempts)
        items = [
            EvidenceItem(
                evidence_id=hit.evidence_id,
                card_id=hit.card_id,
                quote=hit.quote,
                source_title=hit.title,
                source=hit.source,
                url=hit.url,
                retrieved_at=response.retrieved_at,
                # One card is one project. Mentions on several platforms stay one source.
                independent_source_id=hit.card_id,
            )
            for hit in response.items
        ]
        return EvidenceResult(
            provider=self.name,
            mode="live",
            retrieved_at=datetime.now(UTC),
            items=items,
            pages=pages,
            embedding_model=response.embedding_model,
            downstream=attempts,
        )

    async def _recorded_search(
        self, request: SearchRequest, attempts: list[DownstreamAttempt]
    ) -> SearchResponse:
        start, clock = datetime.now(UTC), time.perf_counter()
        outcome = TraceOutcome.SUCCEEDED
        try:
            return await self._search(request)
        except (TransientError, EvidenceUnavailable) as exc:
            outcome = (
                TraceOutcome.TIMED_OUT
                if isinstance(exc.__cause__, httpx2.TimeoutException)
                else TraceOutcome.FAILED
            )
            exc.attempts = attempts
            raise
        except asyncio.CancelledError:
            outcome = TraceOutcome.CANCELLED
            raise
        finally:
            attempts.append(
                DownstreamAttempt(
                    module=TraceModule.KNOWLEDGE,
                    operation="kb_search",
                    outcome=outcome,
                    started_at=start,
                    finished_at=max(start, datetime.now(UTC)),
                    latency_ms=round((time.perf_counter() - clock) * 1000),
                )
            )

    async def _search(self, request: SearchRequest) -> SearchResponse:
        try:
            response = await self._kb.post(
                self._search_url, content=request.model_dump_json(), headers=self._headers
            )
        except httpx2.HTTPError as exc:
            raise TransientError("knowledge base unreachable") from exc
        if response.status_code >= 500 or response.status_code == 429:
            raise TransientError(f"knowledge base status {response.status_code}")
        if response.status_code != 200:
            raise EvidenceUnavailable(f"knowledge base status {response.status_code}")
        try:
            return SearchResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise EvidenceUnavailable("knowledge base returned an invalid response") from exc

    async def _scout(
        self, idea_text: str, limit: int | None, attempts: list[DownstreamAttempt]
    ) -> int | None:
        assert self._scouts is not None
        query = keywords(idea_text)
        if not query:
            return 0
        pages = 0
        complete = True
        sources = self._scout_sources if limit is None else self._scout_sources[:limit]
        for source in sources:
            body = ScoutRunRequest(
                source=source,
                query=query,
                max_records=30,
                page_limit=None if limit is None else 1,
            )
            try:
                response = await self._scouts.post(
                    "/internal/scout/run", content=body.model_dump_json(), headers=self._headers
                )
                response.raise_for_status()
                report = ScoutRunReport.model_validate_json(response.content)
                pages += report.requests
                attempts.extend(report.page_attempts)
            except (httpx2.HTTPError, ValidationError):
                complete = False
        return pages if complete else None
