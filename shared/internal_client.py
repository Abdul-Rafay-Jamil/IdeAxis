"""Synchronous client for the internal JSON APIs, with typed error mapping."""

from typing import Any

import httpx2
from pydantic import BaseModel

from shared.errors import ERRORS_BY_CODE, UpstreamUnavailable
from shared.http import ApiError
from shared.internal import HEADER


class InternalClient:
    def __init__(self, client: httpx2.Client, token: str) -> None:
        self._client = client
        self._headers = {HEADER: token}

    def call(
        self,
        method: str,
        path: str,
        *,
        body: BaseModel | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Return the decoded JSON body. Known error codes become their domain errors."""
        headers = dict(self._headers)
        content = None
        if body is not None:
            content = body.model_dump_json()
            headers["Content-Type"] = "application/json"
        try:
            response = self._client.request(
                method, path, content=content, params=params, headers=headers
            )
        except httpx2.HTTPError as exc:
            raise UpstreamUnavailable from exc
        if response.status_code < 300:
            return response.json()
        code = _error_code(response)
        error = ERRORS_BY_CODE.get(code or "")
        if error is not None and response.status_code < 500:
            raise error
        if response.status_code == 403 and code == "forbidden":
            raise ApiError(403, "forbidden")
        if response.status_code == 429:
            raise ApiError(429, "rate_limited", {"Retry-After": "60"})
        raise UpstreamUnavailable

    def ready(self) -> bool:
        try:
            return self._client.get("/ready").status_code == 200
        except httpx2.HTTPError:
            return False


def _error_code(response: httpx2.Response) -> str | None:
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None
    return code if isinstance(code, str) else None
