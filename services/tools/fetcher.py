"""The single controlled exit to the internet (M5).

Order of checks for every fetch: allow-listed connector and endpoint, validated parameters, daily
quota, cache, robots.txt, destination address check, per-host spacing, bounded request with no
redirects and a size cap, bounded retries, JSON decoding and sanitisation.
"""

import asyncio
import email.utils
import ipaddress
import json
import logging
import os
import socket
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx2

from services.tools.connectors import ALLOWED_HOSTS, CONNECTORS, Connector, InvalidParams
from services.tools.sanitize import sanitize
from shared.schemas.kb import FetchRequest, FetchResponse, Source
from shared.schemas.runs import DownstreamAttempt, TraceModule, TraceOutcome

logger = logging.getLogger("ideaxis.tools")

Resolver = Callable[[str], Awaitable[list[str]]]
Sleep = Callable[[float], Awaitable[None]]
Clock = Callable[[], float]


class FetchError(Exception):
    """A refused or failed fetch with a stable error code for the caller."""

    def __init__(self, code: str, status: int, retry_after: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.attempts: list[DownstreamAttempt] = []
        self.retry_after = retry_after


async def system_resolver(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_link_local)


@dataclass
class FetchLimits:
    timeout_seconds: float = 10.0
    max_bytes: int = 2_000_000
    attempts: int = 3
    backoff_seconds: float = 1.0
    max_retry_after_seconds: int = 120
    robots_ttl_seconds: int = 24 * 3600
    cache_entries: int = 512


class TtlCache:
    def __init__(self, entries: int, clock: Clock) -> None:
        self._data: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self._entries = entries
        self._clock = clock

    def get(self, key: str) -> object | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if expires < self._clock():
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: object, ttl: float) -> None:
        self._data[key] = (self._clock() + ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self._entries:
            self._data.popitem(last=False)


class Fetcher:
    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        user_agent: str,
        limits: FetchLimits | None = None,
        connectors: Mapping[Source, Connector] = CONNECTORS,
        resolver: Resolver = system_resolver,
        sleep: Sleep = asyncio.sleep,
        clock: Clock = time.monotonic,
        environ: Mapping[str, str] = os.environ,
    ) -> None:
        self._client = client
        self._ua = user_agent
        self._limits = limits or FetchLimits()
        self._connectors = connectors
        self._resolve = resolver
        self._sleep = sleep
        self._clock = clock
        self._environ = environ
        self._cache = TtlCache(self._limits.cache_entries, clock)
        self._robots: dict[str, tuple[float, RobotFileParser]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._last_call: dict[str, float] = {}
        self._blocked_until: dict[str, float] = {}
        self._quota_day = ""
        self._used: dict[str, int] = {}

    # ------------------------------------------------------------------ public API

    async def fetch(self, request: FetchRequest) -> FetchResponse:
        connector = self._connectors.get(request.source)
        if connector is None:
            raise FetchError("unknown_source", 400)
        try:
            url = connector.url(request.endpoint, request.params)
        except KeyError as exc:
            raise FetchError("unknown_endpoint", 400) from exc
        except InvalidParams as exc:
            raise FetchError("invalid_params", 422) from exc
        cached = self._cache.get(url)
        if isinstance(cached, tuple):
            data: object = cached[0]
            flagged: int = cached[1]
            self._trace(request, 200, 0.0, cached=True)
            return self._response(request, 200, data, flagged, cached=True)
        attempts: list[DownstreamAttempt] = []
        limit = min(request.max_attempts or self._limits.attempts, self._limits.attempts)
        self._charge_quota(connector)
        started = time.perf_counter()
        try:
            await self._check_robots(connector, urlsplit(url).path, attempts, limit)
            status, body = await self._get(connector, url, attempts, limit, "fetch_page")
        except FetchError as exc:
            exc.attempts = attempts
            raise
        try:
            decoded = json.loads(body)
        except ValueError as exc:
            failure = FetchError("malformed_response", 502)
            failure.attempts = attempts
            raise failure from exc
        data, flagged = sanitize(decoded)
        self._cache.set(url, (data, flagged), connector.cache_ttl_seconds)
        self._trace(request, status, time.perf_counter() - started, cached=False)
        return self._response(request, status, data, flagged, cached=False).model_copy(
            update={"attempts": attempts}
        )

    def usage(self) -> dict[str, dict[str, int]]:
        return {
            source: {"used_today": self._used.get(source, 0), "daily_quota": c.daily_quota}
            for source, c in self._connectors.items()
        }

    # ------------------------------------------------------------------ internals

    def _response(
        self, request: FetchRequest, status: int, data: object, flagged: int, *, cached: bool
    ) -> FetchResponse:
        return FetchResponse(
            source=request.source,
            endpoint=request.endpoint,
            status=status,
            fetched_at=datetime.now(UTC),
            cached=cached,
            sanitized_fields=flagged,
            data=data,
        )

    def _charge_quota(self, connector: Connector) -> None:
        day = datetime.now(UTC).date().isoformat()
        if day != self._quota_day:
            self._quota_day, self._used = day, {}
        used = self._used.get(connector.source, 0)
        if used >= connector.daily_quota:
            raise FetchError("quota_exhausted", 429, retry_after=3600)
        self._used[connector.source] = used + 1

    async def _check_robots(
        self,
        connector: Connector,
        path: str,
        attempts: list[DownstreamAttempt],
        limit: int,
    ) -> None:
        entry = self._robots.get(connector.host)
        if entry is None or entry[0] < self._clock():
            parser = RobotFileParser()
            try:
                status, body = await self._get(
                    connector,
                    f"https://{connector.host}/robots.txt",
                    attempts,
                    limit,
                    "fetch_robots",
                )
            except FetchError as exc:
                if exc.code in {"destination_blocked", "dns_failure", "rate_limited"}:
                    raise
                if exc.code != "upstream_status_404":
                    raise FetchError("robots_unavailable", 503) from exc
                parser.parse([])  # no robots.txt: everything allowed
            else:
                parser.parse(body.decode("utf-8", "replace").splitlines())
            entry = (self._clock() + self._limits.robots_ttl_seconds, parser)
            self._robots[connector.host] = entry
        if not entry[1].can_fetch(self._ua, path):
            raise FetchError("robots_disallowed", 403)

    async def _check_destination(self, host: str) -> None:
        if host not in ALLOWED_HOSTS:
            raise FetchError("destination_blocked", 403)
        try:
            addresses = await self._resolve(host)
        except OSError as exc:
            raise FetchError("dns_failure", 502) from exc
        if not addresses or not all(is_public_address(a) for a in addresses):
            raise FetchError("destination_blocked", 403)

    async def _space(self, connector: Connector) -> None:
        now = self._clock()
        blocked = self._blocked_until.get(connector.host, 0.0)
        if blocked > now:
            raise FetchError("rate_limited", 429, retry_after=int(blocked - now) + 1)
        wait = self._last_call.get(connector.host, -1e9) + connector.min_interval_seconds - now
        if wait > 0:
            await self._sleep(wait)
        self._last_call[connector.host] = self._clock()

    async def _get(
        self,
        connector: Connector,
        url: str,
        attempts: list[DownstreamAttempt],
        limit: int,
        operation: str,
    ) -> tuple[int, bytes]:
        host = urlsplit(url).hostname or ""
        lock = self._locks.setdefault(connector.host, asyncio.Lock())
        headers = {"User-Agent": self._ua, **connector.headers}
        token = self._environ.get(connector.token_env) if connector.token_env else None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        last: FetchError | None = None
        for attempt in range(1, limit + 1):
            async with lock:
                await self._check_destination(host)
                await self._space(connector)
                start, clock = datetime.now(UTC), time.perf_counter()
                outcome = TraceOutcome.SUCCEEDED
                try:
                    return await self._once(connector, url, headers)
                except FetchError as exc:
                    outcome = (
                        TraceOutcome.TIMED_OUT
                        if exc.code == "upstream_timeout"
                        else TraceOutcome.FAILED
                    )
                    last = exc
                    if exc.code not in {"upstream_timeout", "upstream_unavailable"} and not (
                        exc.code.startswith("upstream_status_5")
                    ):
                        raise
                except asyncio.CancelledError:
                    outcome = TraceOutcome.CANCELLED
                    raise
                finally:
                    attempts.append(
                        DownstreamAttempt(
                            module=TraceModule.TOOLS,
                            operation=operation,
                            started_at=start,
                            finished_at=max(start, datetime.now(UTC)),
                            latency_ms=round((time.perf_counter() - clock) * 1000),
                            outcome=outcome,
                        )
                    )
            if attempt < limit:
                await self._sleep(self._limits.backoff_seconds * 2 ** (attempt - 1))
        assert last is not None
        raise last

    async def _once(
        self, connector: Connector, url: str, headers: Mapping[str, str]
    ) -> tuple[int, bytes]:
        try:
            async with self._client.stream(
                "GET",
                url,
                headers=dict(headers),
                timeout=self._limits.timeout_seconds,
                follow_redirects=False,
            ) as response:
                status = response.status_code
                if 300 <= status < 400:
                    raise FetchError("redirect_blocked", 502)
                if status == 429 or (status == 403 and _rate_limit_exhausted(response.headers)):
                    retry = min(
                        _retry_after(response.headers, time.time()),
                        self._limits.max_retry_after_seconds,
                    )
                    self._blocked_until[connector.host] = self._clock() + retry
                    raise FetchError("rate_limited", 429, retry_after=retry)
                if status >= 400:
                    raise FetchError(f"upstream_status_{status}", 502)
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > self._limits.max_bytes:
                    raise FetchError("response_too_large", 502)
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > self._limits.max_bytes:
                        raise FetchError("response_too_large", 502)
                return status, bytes(body)
        except httpx2.TimeoutException as exc:
            raise FetchError("upstream_timeout", 504) from exc
        except httpx2.HTTPError as exc:
            raise FetchError("upstream_unavailable", 502) from exc

    def _trace(self, request: FetchRequest, status: int, seconds: float, *, cached: bool) -> None:
        # Parameter names only: values may carry user idea text and credentials never appear.
        logger.info(
            "tool_fetch",
            extra={
                "fields": {
                    "source": request.source,
                    "endpoint": request.endpoint,
                    "param_names": sorted(request.params),
                    "status": status,
                    "cached": cached,
                    "latency_ms": round(seconds * 1000, 1),
                }
            },
        )


def _rate_limit_exhausted(headers: httpx2.Headers) -> bool:
    return headers.get("x-ratelimit-remaining") == "0"


def _retry_after(headers: httpx2.Headers, now: float) -> int:
    value = headers.get("retry-after")
    if value:
        if value.isdigit():
            return max(int(value), 1)
        parsed = email.utils.parsedate_to_datetime(value)
        return max(int(parsed.timestamp() - now), 1)
    reset = headers.get("x-ratelimit-reset")
    if reset and reset.isdigit():
        return max(int(reset) - int(now), 1)
    return 60
