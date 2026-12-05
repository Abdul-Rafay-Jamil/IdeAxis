"""Real scoring for M3: the four M9 agents over the authenticated internal API.

Each ``M9ValidationAgent`` is one logical agent; M3 still runs all four in parallel. Model
concurrency is bounded inside M10, so parallel agents queue there instead of overloading a
small CPU model. There is no silent fallback to mock scores: when M9 fails, the run fails with
a stable error code.
"""

from collections.abc import Mapping

import httpx2

from services.orchestrator.ports import TransientError
from services.orchestrator.workflow import InvalidScorerOutput
from shared.attempt_headers import reported_attempts
from shared.internal import HEADER
from shared.schemas.scoring import ScoringRequest
from shared.schemas.verdict import Dimension

AGENT_DIMENSIONS: dict[str, tuple[Dimension, ...]] = {
    "demand_pain": (Dimension.DEMAND_PAIN,),
    "competition_differentiation": (Dimension.COMPETITION, Dimension.DIFFERENTIATION),
    "feasibility": (Dimension.FEASIBILITY, Dimension.LEARNING),
    "risk": (Dimension.RISK,),
}


class M9ValidationAgent:
    budgeted_generation = True

    def __init__(self, name: str, client: httpx2.AsyncClient, token: str) -> None:
        self.name = name
        self.dimensions = AGENT_DIMENSIONS[name]
        self._client = client
        self._headers = {HEADER: token, "Content-Type": "application/json"}

    async def score(self, request: ScoringRequest) -> Mapping[str, object]:
        excluded = {name for name in ("local_only", "selective") if not getattr(request, name)}
        try:
            response = await self._client.post(
                "/internal/score",
                content=request.model_dump_json(exclude=excluded),
                headers=self._headers,
            )
        except httpx2.HTTPError as exc:
            raise TransientError("scoring agents unreachable") from exc
        status = response.status_code
        # 502 means the model output failed validation (not transient); other 5xx and 429 are.
        transient = status == 429 or (status >= 500 and status != 502)
        if transient:
            raise TransientError(
                f"scoring agents status {status}", reported_attempts(response.headers)
            )
        if response.status_code != 200:
            raise InvalidScorerOutput(
                f"scoring agents status {response.status_code}", reported_attempts(response.headers)
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise InvalidScorerOutput("scoring agents returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise InvalidScorerOutput("scoring agents returned a non-object")
        return data  # validated against the contract by the workflow


class M9ScorerIdentity:
    """Rubric set and M10 model tag, used in the scoring cache key."""

    def __init__(self, client: httpx2.AsyncClient, token: str) -> None:
        self._client = client
        self._headers = {HEADER: token}

    async def identity(self) -> str:
        try:
            response = await self._client.get("/internal/agents", headers=self._headers)
            data = response.json() if response.status_code == 200 else None
        except (httpx2.HTTPError, ValueError) as exc:
            raise TransientError("scoring agents unreachable") from exc
        try:
            rubrics = str(data["rubrics_version"])  # type: ignore[index]
            model = data["model"]["model"]  # type: ignore[index]
            return f"m9:{rubrics}|{model['tag']}|{model.get('artifact_sha256') or 'none'}"
        except (KeyError, TypeError) as exc:
            raise TransientError("scorer identity unavailable") from exc


def m9_agents(client: httpx2.AsyncClient, token: str) -> list[M9ValidationAgent]:
    return [M9ValidationAgent(name, client, token) for name in AGENT_DIMENSIONS]
