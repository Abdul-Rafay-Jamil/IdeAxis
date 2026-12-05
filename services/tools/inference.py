"""Hosted model access for M10, through the single controlled internet exit (M5).

Disabled unless an operator configures one HTTPS base URL, a model and an API key (a Secret).
M10 never sees the key or chooses the host. Like ``/internal/fetch``, every call checks that
the host resolves only to public addresses, never follows redirects, caps the response size and
counts against a daily quota. Prompts and completions are never logged.

The provider must expose an OpenAI-compatible ``/chat/completions`` endpoint. Which provider
to use is a project decision recorded in ADR 007; none is configured in the repository.
"""

import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx2

from services.tools.fetcher import FetchError, is_public_address
from shared.schemas.inference import (
    HostedIdentity,
    HostedInferenceRequest,
    HostedInferenceResponse,
    Usage,
)

Resolver = Callable[[str], Awaitable[list[str]]]
MAX_RESPONSE_BYTES = 200_000


@dataclass(frozen=True)
class HostedConfig:
    base_url: str
    model: str
    api_key: str
    price_in_per_mtok: float = 0.0
    price_out_per_mtok: float = 0.0
    daily_requests: int = 200
    max_tokens: int = 600
    timeout_seconds: float = 60.0
    # Reasoning models (decision D6). A reasoning model can spend the whole budget on hidden
    # reasoning and return nothing, so the effort is pinned low and the cap is raised.
    reasoning_effort: str | None = None  # low/medium/high, none/default (Qwen); None: nothing
    token_param: str = "max_tokens"  # some providers want "max_completion_tokens"
    strict_schema: bool = True
    # "json_object" for models without json_schema support (Allam): valid JSON, no schema guarantee.
    response_format: str = "json_schema"

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""


def check_base_url(url: str) -> str:
    """Reject anything but a plain HTTPS URL with a DNS host name (no IP literal, no userinfo)."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not host or parts.username or parts.password or parts.query:
        raise ValueError("the inference base URL must be a plain https:// URL")
    try:
        is_public_address(host)
    except ValueError:
        return url.rstrip("/")
    raise ValueError("the inference base URL must use a host name, not an IP address")


# Groq's strict mode documents only: typed primitives, enum, array, object, anyOf (null unions),
# every property required and additionalProperties false. It is silent on these value
# constraints and on untyped or null-bearing enums, and rejected our schema, so the provider-
# facing copy drops them. The application still enforces every one of them after the reply
# (``shared/inference_checks.check_judgment``); only the provider-side hint is simplified.
_UNDOCUMENTED_KEYWORDS = frozenset(
    {
        "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength",
        "minItems", "maxItems", "uniqueItems", "pattern", "format",
    }
)  # fmt: skip


def strict_provider_schema(schema: object) -> Any:
    """A copy of a JSON schema limited to constructs Groq documents for strict mode."""
    if isinstance(schema, list):
        return [strict_provider_schema(s) for s in schema]
    if not isinstance(schema, dict):
        return schema
    node = {k: v for k, v in schema.items() if k not in _UNDOCUMENTED_KEYWORDS}
    if isinstance(node.get("properties"), dict):
        node["properties"] = {k: strict_provider_schema(v) for k, v in node["properties"].items()}
    for key in ("items", "anyOf"):
        if key in node:
            node[key] = strict_provider_schema(node[key])
    enum = node.get("enum")
    if isinstance(enum, list):  # an enum needs a type; a null member becomes an anyOf branch
        values = [v for v in enum if v is not None]
        rest = {k: v for k, v in node.items() if k not in ("enum", "type")}
        branch = {**rest, "type": "string", "enum": values}
        return {"anyOf": [branch, {"type": "null"}]} if len(values) < len(enum) else branch
    kinds = node.get("type")
    if isinstance(kinds, list) and "null" in kinds and len(kinds) == 2:
        (kind,) = [k for k in kinds if k != "null"]
        rest = {k: v for k, v in node.items() if k != "type"}
        return {"anyOf": [{**rest, "type": kind}, {"type": "null"}]}
    return node


_JUDGMENT_FIELDS = frozenset(
    {
        "evidence_ids", "reason", "basis", "abstain", "score", "confidence",
        "estimated_build_hours", "legal_or_safety_blocker", "duplicate_product",
        "duplicate_evidence_id",
    }
)  # fmt: skip
_LIMIT_KIND = re.compile(r"\((TPM|TPD|RPM|RPD)\)")
_LIMIT_NUMBERS = {k: re.compile(rf"\b{k}\s+(\d{{1,9}})\b") for k in ("Limit", "Used", "Requested")}


def _rate_limit_detail(response: httpx2.Response) -> str:
    """Which limit a 429 hit and its three numbers, never the organisation or the message.

    Providers word these as "... (TPM): Limit 8000, Used 7312, Requested 1700"; only the kind and
    three integers are kept. They show whether the requested size includes the output cap.
    """
    try:
        message = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return ""
    kind = _LIMIT_KIND.search(message) if isinstance(message, str) else None
    if kind is None:
        return ""
    numbers = [f"{k.lower()}={m.group(1)}" for k, r in _LIMIT_NUMBERS.items()
               if (m := r.search(message))]  # fmt: skip
    return ":" + ":".join([kind.group(1), ",".join(numbers)] if numbers else [kind.group(1)])


def _generation_shape(text: str) -> list[str]:
    """Shape of a rejected generation: size, JSON validity, which schema fields it named."""
    parts = [f"gen_chars={len(text)}", f"gen_think={'yes' if '<think>' in text else 'no'}"]
    try:
        data = json.loads(text)
    except ValueError:
        parts.append("gen_json=invalid")
        return parts
    if isinstance(data, dict):
        known = sorted(k for k in data if k in _JUDGMENT_FIELDS)
        parts += ["gen_json=valid", "gen_keys=" + "|".join(known)]
        parts.append(f"gen_other_keys={len(data) - len(known)}")
    else:
        parts.append("gen_json=not_object")
    return parts


_SAFE_ERROR_FIELDS = ("type", "param", "code")  # never "message": it can echo schema or content


def _safe_upstream_detail(response: httpx2.Response) -> str:
    """A short, safe suffix naming which parameter the provider rejected.

    Only ``type``/``param``/``code`` from an OpenAI-style ``error`` object are used: short fixed
    labels and JSON-pointer-like parameter paths (for example
    ``response_format.json_schema.schema.properties.x``), never the free-text ``message``, which
    could echo back prompt or evidence content. Anything that fails to parse yields "".
    """
    try:
        error = response.json().get("error")
    except ValueError:
        return ""
    if not isinstance(error, dict):
        return ""
    parts = [
        f"{field}={error[field][:80]}"
        for field in _SAFE_ERROR_FIELDS
        if isinstance(error.get(field), str) and error[field]
    ]
    generation = error.get("failed_generation")
    if isinstance(generation, str):  # shape only: size and field names, never its content
        parts += _generation_shape(generation)
    return (":" + ",".join(parts)) if parts else ""


class HostedInference:
    def __init__(
        self,
        client: httpx2.AsyncClient,
        config: HostedConfig | None,
        resolver: Resolver,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._config = config
        self._resolver = resolver
        self._clock = clock
        self._day = ""
        self._count = 0

    def identity(self) -> HostedIdentity:
        if self._config is None:
            return HostedIdentity(enabled=False)
        return HostedIdentity(enabled=True, host=self._config.host, model=self._config.model)

    async def complete(self, request: HostedInferenceRequest) -> HostedInferenceResponse:
        config = self._config
        if config is None:
            raise FetchError("inference_disabled", 503)
        self._charge(config)
        addresses = await self._resolver(config.host)
        if not addresses or not all(is_public_address(a) for a in addresses):
            raise FetchError("destination_blocked", 403)
        body: dict[str, object] = {
            "model": config.model,
            "messages": [m.model_dump() for m in request.messages],
            config.token_param: min(request.max_tokens, config.max_tokens),
            "temperature": 0,
        }
        if config.reasoning_effort:
            body["reasoning_effort"] = config.reasoning_effort
        if request.json_schema is not None and config.response_format == "json_object":
            body["response_format"] = {"type": "json_object"}
        elif request.json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "judgment",
                    "strict": config.strict_schema,
                    "schema": strict_provider_schema(request.json_schema)
                    if config.strict_schema
                    else request.json_schema,
                },
            }
        try:
            response = await self._client.post(
                f"{config.base_url}/chat/completions",
                content=json.dumps(body),
                headers={
                    "Authorization": f"Bearer {config.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=config.timeout_seconds,
                follow_redirects=False,
            )
        except httpx2.TimeoutException as exc:
            raise FetchError("upstream_timeout", 504) from exc
        except httpx2.HTTPError as exc:
            raise FetchError("upstream_unavailable", 502) from exc
        if 300 <= response.status_code < 400:
            raise FetchError("redirect_refused", 502)
        if response.status_code == 429:
            wait = response.headers.get("retry-after", "")
            seconds = min(max(int(wait), 1), 120) if wait.isdigit() else 60
            raise FetchError(f"rate_limited{_rate_limit_detail(response)}", 429, seconds)
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise FetchError("upstream_response_too_large", 502)
        if response.status_code != 200:
            # Diagnostic only: the provider's own HTTP status, and (for an OpenAI-style error
            # body) its short type/param/code labels, never its free-text message, headers or
            # the key — enough to tell auth from a bad schema parameter from a provider outage.
            code = f"upstream_status_{response.status_code}{_safe_upstream_detail(response)}"
            raise FetchError(code, 502)
        try:
            data = response.json()
            content = str(data["choices"][0]["message"]["content"] or "")
            usage = data.get("usage") or {}
            tokens_in = int(usage.get("prompt_tokens") or 0)
            tokens_out = int(usage.get("completion_tokens") or 0)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise FetchError("upstream_bad_response", 502) from exc
        cost = (
            tokens_in * config.price_in_per_mtok + tokens_out * config.price_out_per_mtok
        ) / 1_000_000
        return HostedInferenceResponse(
            content=content[:20_000],
            model=config.model[:256],
            host=config.host,
            usage=Usage(tokens_in=tokens_in, tokens_out=tokens_out, cost_usd=round(cost, 6)),
        )

    def usage(self) -> dict[str, int | str]:
        return {"day": self._day, "requests": self._count}

    def _charge(self, config: HostedConfig) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime(self._clock()))
        if day != self._day:
            self._day, self._count = day, 0
        if self._count >= config.daily_requests:
            raise FetchError("quota_exhausted", 429, 3600)
        self._count += 1
