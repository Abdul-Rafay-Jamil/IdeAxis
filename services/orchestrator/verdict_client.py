"""HTTP client for the internal M11 Verdict Engine API."""

import httpx2
from pydantic import ValidationError

from services.orchestrator.ports import TransientError, VerdictRejected
from shared.schemas.verdict import Verdict, VerdictRequest
from shared.schemas.verdict_analysis import ChallengeRequest, ChallengeResult, WhatIfResult


class HttpVerdictClient:
    def __init__(self, client: httpx2.AsyncClient) -> None:
        self._client = client

    async def evaluate(self, request: VerdictRequest) -> Verdict:
        try:
            response = await self._client.post(
                "/verdict",
                content=request.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
        except httpx2.TransportError as exc:
            raise TransientError("verdict service unreachable") from exc
        if response.status_code >= 500:
            raise TransientError("verdict service error")
        if response.status_code != 200:
            raise VerdictRejected(f"status {response.status_code}")
        try:
            return Verdict.model_validate_json(response.content)
        except ValidationError as exc:
            raise VerdictRejected("invalid verdict response") from exc

    async def challenge(self, request: ChallengeRequest) -> ChallengeResult:
        try:
            response = await self._client.post(
                "/challenge",
                content=request.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
        except httpx2.TransportError as exc:
            raise TransientError("verdict service unreachable") from exc
        if response.status_code >= 500 or response.status_code == 429:
            raise TransientError("verdict service error")
        if response.status_code != 200:
            raise VerdictRejected("M11 rejected reviewed objections")
        try:
            return ChallengeResult.model_validate_json(response.content)
        except ValidationError as exc:
            raise VerdictRejected("invalid M11 challenge response") from exc

    async def ready(self) -> bool:
        try:
            return (await self._client.get("/ready")).status_code == 200
        except httpx2.HTTPError:
            return False

    async def what_if(self, request: VerdictRequest) -> WhatIfResult:
        try:
            response = await self._client.post("/whatif", json=request.model_dump(mode="json"))
            response.raise_for_status()
            return WhatIfResult.model_validate_json(response.content)
        except (httpx2.HTTPError, ValidationError) as exc:
            raise TransientError("what-if service unavailable") from exc
