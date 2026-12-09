"""Inference providers behind one interface, so M10 is not tied to one model or runtime.

- ``LlamaCppProvider``: a local GGUF model (pretrained or fine-tuned) served by the llama.cpp
  server running next to M10 in the same pod, over its OpenAI-compatible API.
- ``HostedProvider``: a hosted model reached only through M5 ``/internal/inference``.
- ``FixtureProvider``: deterministic TEST output for offline development and CI. Its identity
  kind is ``fixture`` and every reason says so; it is never presented as inference.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx2
from pydantic import ValidationError

from shared.internal import HEADER
from shared.schemas.inference import (
    ChatMessage,
    Extra,
    HostedIdentity,
    HostedInferenceRequest,
    HostedInferenceResponse,
    ModelIdentity,
    ModelScoreRequest,
    model_tag,
)


class ProviderError(Exception):
    """The provider could not produce output. ``code`` is stable and safe to log."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Generation:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    tokens_reported: bool = True


class Provider(Protocol):
    identity: ModelIdentity

    async def generate(
        self,
        request: ModelScoreRequest,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        max_tokens: int,
        *,
        temperature: float = 0.0,
        seed: int = 0,
    ) -> Generation: ...

    async def ready(self) -> bool: ...


def local_identity(model_id: str, entry: dict[str, Any], runtime: str) -> ModelIdentity:
    kind = entry["kind"]
    return ModelIdentity(
        tag=model_tag(kind, model_id, entry["revision"]),
        kind=kind,
        name=model_id,
        base_model=entry["base_model"],
        revision=entry["revision"],
        artifact=entry["artifact"],
        artifact_sha256=entry["sha256"],
        runtime=runtime,
        license=entry["license"],
    )


def consistent_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Decoding schema that makes the output's own consistency rules unbreakable.

    A union of objects: either an abstention (no score, no confidence, no citation, no gate
    claim) or a scored reply that cites evidence (profile-based feasibility may cite none) and,
    when it names a legal or safety blocker, scores 1 or less. It only narrows what the runtime
    may emit; every reply is still checked by the application's validators.
    """
    props = schema.get("properties")
    if not isinstance(props, dict) or not {"abstain", "score", "confidence"} <= props.keys():
        return schema
    null: dict[str, Any] = {"type": "null"}
    gates = [
        k
        for k in ("legal_or_safety_blocker", "duplicate_product", "duplicate_evidence_id")
        if k in props
    ]
    abstained = {
        **props,
        "abstain": {"enum": [True]},
        "score": null,
        "confidence": null,
        "evidence_ids": {**props["evidence_ids"], "maxItems": 0},
        **{k: null for k in gates},
    }
    basis = props.get("basis", {})
    profile_allowed = "profile" in (basis.get("enum") or []) if isinstance(basis, dict) else False
    cited = props["evidence_ids"] if profile_allowed else {**props["evidence_ids"], "minItems": 1}
    number = {k: v for k, v in props["score"].items() if k != "type"}
    confidence = {k: v for k, v in props["confidence"].items() if k != "type"}
    scored = {
        **props,
        "abstain": {"enum": [False]},
        "score": {"type": "number", **number},
        "confidence": {"type": "number", **confidence},
        "evidence_ids": cited,
    }
    variants = [abstained, scored]
    if "legal_or_safety_blocker" in props:
        no_blocker = {**scored, "legal_or_safety_blocker": null}
        named = {
            **scored,
            "score": {"type": "number", "minimum": 0, "maximum": 1},
            "legal_or_safety_blocker": {"type": "string", "minLength": 1, "maxLength": 256},
        }
        variants = [abstained, no_blocker, named]
    return {
        "anyOf": [
            {**schema, "properties": variant, "required": list(variant)} for variant in variants
        ]
    }


class LlamaCppProvider:
    def __init__(
        self, client: httpx2.AsyncClient, model_id: str, entry: dict[str, Any], runtime: str
    ) -> None:
        self._client = client
        self._artifact = entry["artifact"]
        self._template_kwargs = dict(entry.get("chat_template_kwargs") or {})
        self.identity = local_identity(model_id, entry, runtime)

    async def generate(
        self,
        request: ModelScoreRequest,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        max_tokens: int,
        *,
        temperature: float = 0.0,
        seed: int = 0,
    ) -> Generation:
        if request.input_tokens_per_attempt is not None:
            return await self._bounded_generate(
                messages,
                schema,
                request.input_tokens_per_attempt,
                max_tokens,
                temperature,
                seed,
            )
        body: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "seed": seed,
            "max_tokens": max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "judgment",
                    "strict": True,
                    "schema": consistent_schema(schema),
                },
            },
        }
        if self._template_kwargs:
            body["chat_template_kwargs"] = self._template_kwargs
        try:
            response = await self._client.post("/v1/chat/completions", json=body)
        except httpx2.TimeoutException as exc:
            raise ProviderError("runtime_timeout") from exc
        except httpx2.HTTPError as exc:
            raise ProviderError("runtime_unavailable") from exc
        if response.status_code != 200:
            raise ProviderError("runtime_busy" if response.status_code == 503 else "runtime_error")
        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"] or ""
            usage = data.get("usage") or {}
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("runtime_bad_response") from exc
        return Generation(
            text=str(text),
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            tokens_reported=all(
                type(usage.get(key)) is int and usage[key] >= 0
                for key in ("prompt_tokens", "completion_tokens")
            ),
        )

    async def _bounded_generate(
        self,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        input_limit: int,
        output_limit: int,
        temperature: float = 0.0,
        seed: int = 0,
    ) -> Generation:
        async def post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
            try:
                response = await self._client.post(path, json=payload)
            except httpx2.TimeoutException as exc:
                raise ProviderError("runtime_timeout") from exc
            except httpx2.HTTPError as exc:
                raise ProviderError("runtime_unavailable") from exc
            if response.status_code != 200:
                raise ProviderError("runtime_bounded_request_rejected")
            try:
                value = response.json()
            except ValueError as exc:
                raise ProviderError("runtime_bad_response") from exc
            if not isinstance(value, dict):
                raise ProviderError("runtime_bad_response")
            return value

        template: dict[str, Any] = {"messages": messages}
        if self._template_kwargs:
            template["chat_template_kwargs"] = self._template_kwargs
        prompt = (await post("/apply-template", template)).get("prompt")
        if not isinstance(prompt, str) or not prompt:
            raise ProviderError("runtime_bad_template")
        result = await post(
            "/tokenize", {"content": prompt, "add_special": True, "parse_special": True}
        )
        tokens = result.get("tokens")
        if (
            not isinstance(tokens, list)
            or not tokens
            or any(type(t) is not int or t < 0 for t in tokens)
        ):
            raise ProviderError("runtime_bad_tokenization")
        if len(tokens) > input_limit:
            raise ProviderError("input_token_budget_exceeded")
        # Pass the measured IDs directly. No second, potentially different tokenization.
        response = await post(
            "/completion",
            {
                "prompt": tokens,
                "n_predict": output_limit,
                "json_schema": consistent_schema(schema),
                "temperature": temperature,
                "seed": seed,
                "stream": False,
                "return_tokens": True,
            },
        )
        content = response.get("content")
        emitted = response.get("tokens_predicted")
        if (
            not isinstance(content, str)
            or type(emitted) is not int
            or not 0 <= emitted <= output_limit
            or response.get("truncated") is not False
        ):
            raise ProviderError("runtime_budget_accounting_invalid")
        return Generation(text=content, tokens_in=len(tokens), tokens_out=emitted)

    async def ready(self) -> bool:
        """Ready only when the runtime is up and serving the pinned artifact."""
        try:
            health = await self._client.get("/health")
            props = await self._client.get("/props")
        except httpx2.HTTPError:
            return False
        if health.status_code != 200 or props.status_code != 200:
            return False
        try:
            path = str(props.json().get("model_path") or "")
        except (ValueError, AttributeError):
            return False
        return bool(Path(path.replace("\\", "/")).name == self._artifact)


_SAFE = re.compile(r"[^a-zA-Z0-9_.:-]+")


class HostedProvider:
    """Calls M5, which owns the API key, the single allowed host and the request quota."""

    def __init__(self, tools: httpx2.AsyncClient, token: str) -> None:
        self._tools = tools
        self._headers = {HEADER: token, "Content-Type": "application/json"}
        self.identity = hosted_identity(HostedIdentity(enabled=False))

    async def refresh(self) -> bool:
        try:
            response = await self._tools.get("/internal/inference/identity", headers=self._headers)
            info = HostedIdentity.model_validate_json(response.content)
        except (httpx2.HTTPError, ValidationError):
            return False
        self.identity = hosted_identity(info)
        return info.enabled

    async def generate(
        self,
        request: ModelScoreRequest,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        max_tokens: int,
        *,
        temperature: float = 0.0,
        seed: int = 0,
    ) -> Generation:
        body = HostedInferenceRequest(
            messages=[ChatMessage.model_validate(m) for m in messages],
            max_tokens=max_tokens,
            json_schema=schema,
        )
        try:
            response = await self._tools.post(
                "/internal/inference", content=body.model_dump_json(), headers=self._headers
            )
        except httpx2.TimeoutException as exc:
            raise ProviderError("hosted_timeout") from exc
        except httpx2.HTTPError as exc:
            raise ProviderError("hosted_unavailable") from exc
        if response.status_code != 200:
            raise ProviderError(
                "hosted_disabled" if response.status_code == 503 else "hosted_error"
            )
        try:
            result = HostedInferenceResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise ProviderError("hosted_bad_response") from exc
        self.identity = hosted_identity(
            HostedIdentity(enabled=True, host=result.host, model=result.model)
        )
        return Generation(
            text=result.content,
            tokens_in=result.usage.tokens_in,
            tokens_out=result.usage.tokens_out,
            cost_usd=result.usage.cost_usd,
        )

    async def ready(self) -> bool:
        return await self.refresh()


def hosted_identity(info: HostedIdentity) -> ModelIdentity:
    name = _SAFE.sub("-", info.model or "unconfigured").strip("-")[:80] or "unconfigured"
    return ModelIdentity(
        tag=model_tag("hosted", name, "unversioned"),
        kind="hosted",
        name=name,
        base_model=info.model or "unconfigured",
        revision="unversioned (hosted API)",
        artifact="none (hosted)",
        runtime=f"hosted via M5: {info.host or 'disabled'}",
        license="provider terms",
    )


FIXTURE_REASON = "Deterministic TEST FIXTURE output; not model inference."


class FixtureProvider:
    """Rule-based JSON for tests. Never configured in a real deployment."""

    identity = ModelIdentity(
        tag=model_tag("fixture", "m10-test-fixture", "fixture-v1"),
        kind="fixture",
        name="m10-test-fixture",
        base_model="none (test fixture)",
        revision="fixture-v1",
        artifact="none",
        runtime="in-process fixture",
        license="n/a",
    )

    def __init__(self, scripted: list[str] | None = None) -> None:
        # Optional scripted raw outputs, replayed in order: recorded-response behaviour tests.
        self._scripted = list(scripted or [])

    async def generate(
        self,
        request: ModelScoreRequest,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        max_tokens: int,
        *,
        temperature: float = 0.0,
        seed: int = 0,
    ) -> Generation:
        if self._scripted:
            return Generation(text=self._scripted.pop(0))
        ids = [item.evidence_id for item in request.evidence[:2]]
        judgment: dict[str, Any] = {
            "abstain": not ids,
            "score": None if not ids else min(5.0, 1.0 + float(len(ids))),
            "confidence": None if not ids else 0.6,
            "evidence_ids": ids,
            "reason": FIXTURE_REASON,
        }
        if Extra.BUILD_HOURS in request.extras:
            available = request.features.get("available_person_hours", 100.0)
            judgment["estimated_build_hours"] = round(max(1.0, available * 0.5), 1)
        if Extra.BLOCKER in request.extras:
            judgment["legal_or_safety_blocker"] = None
        if Extra.DUPLICATE in request.extras:
            judgment["duplicate_product"] = None
            judgment["duplicate_evidence_id"] = None
        return Generation(text=json.dumps(judgment), tokens_in=0, tokens_out=0)

    async def ready(self) -> bool:
        return True
