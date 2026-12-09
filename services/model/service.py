"""M10 scoring: bounded queue, validated output, one retry, explicit hosted fallback.

Guide section 6.2: validate every output against the schema; if invalid, retry once, then fall
back to the hosted model and log the fallback. The fallback is configurable, labelled in the
response (``fallback_used``, the hosted model's identity) and never silent. Nothing here
substitutes a default or fixture score.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from services.model.prompt import PROMPT_VERSION, PROMPT_VERSION_V3, json_schema, render
from services.model.providers import Generation, LlamaCppProvider, Provider, ProviderError
from shared.inference_checks import check_judgment, parse_output, strip_unrequested
from shared.schemas.inference import (
    Attempt,
    ModelJudgment,
    ModelScoreRequest,
    ModelScoreResponse,
    Usage,
)
from shared.schemas.runs import DownstreamAttempt, TraceModule, TraceOutcome

logger = logging.getLogger("ideaxis.model")


class InputTooLarge(Exception):
    pass


class Busy(Exception):
    """The bounded queue is full or the wait for a slot timed out. Safe to retry later."""


class ModelFailure(Exception):
    def __init__(self, message: str, attempts: list[Attempt] | None = None) -> None:
        super().__init__(message)
        self.attempts = [a.telemetry for a in attempts or [] if a.telemetry is not None]


class Unavailable(ModelFailure):
    """No provider produced output (runtime down or timing out), and no fallback applied."""


class OutputInvalid(ModelFailure):
    """Every permitted attempt produced output that failed the deterministic checks."""


@dataclass(frozen=True)
class Limits:
    max_concurrency: int = 1
    max_queue: int = 8
    queue_timeout_seconds: float = 300.0
    generation_timeout_seconds: float = 120.0
    max_input_chars: int = 24_000
    max_output_tokens: int = 400


# Greedy decoding repeats a deterministic mistake, so the one retry samples with a little
# temperature and a different seed. Validation of the retried reply is unchanged.
RETRY_TEMPERATURE = 0.4

# How to fix the validator findings that small models repeat. Fixed text only; none of it
# changes what counts as valid, it only says what a valid reply looks like.
_REMEDIES: tuple[tuple[str, str], ...] = (
    (
        "legal or safety blocker requires a risk score",
        "Name a blocker only when the idea is plainly unlawful or dangerous, and then the risk "
        "score must be 1 or lower. For ordinary concerns such as personal data or privacy, set "
        "legal_or_safety_blocker to null and keep your score.",
    ),
    (
        "duplicate product must cite its evidence id",
        "In this reply set duplicate_product and duplicate_evidence_id to null. Keep citing the "
        "evidence ids that support your score in evidence_ids.",
    ),
    (
        "duplicate product name does not appear",
        "In this reply set duplicate_product and duplicate_evidence_id to null. Keep citing the "
        "evidence ids that support your score in evidence_ids.",
    ),
)


def with_correction(messages: list[dict[str, str]], problems: list[str]) -> list[dict[str, str]]:
    """The same prompt with the validator's findings appended to the last user message.

    The findings and the remedies are fixed text, never model or evidence text. Validation is
    unchanged: the retried output is checked by exactly the same rules.
    """
    shown = problems[:4]
    remedies = [hint for key, hint in _REMEDIES if any(key in problem for problem in shown)]
    note = (
        "Your previous reply was rejected: "
        + "; ".join(shown)
        + ". "
        + " ".join(remedies)
        + " Reply again with one JSON object that follows every rule."
    )
    last = {**messages[-1], "content": messages[-1]["content"] + "\n\n" + note}
    return [*messages[:-1], last]


# Optional gate fields that small models fill in inconsistently. When the validator rejects one,
# the retry's decoding schema allows only null for it: the model can still answer the dimension,
# it just cannot repeat the inconsistent claim. The reply is validated by the same rules.
_GATE_FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("legal or safety blocker", ("legal_or_safety_blocker",)),
    ("duplicate product", ("duplicate_product", "duplicate_evidence_id")),
)


def constrain_retry_schema(
    schema: dict[str, object], problems: list[str]
) -> tuple[dict[str, object], list[str]]:
    """The schema for the retry, and the gate fields it suppresses (empty when none)."""
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return schema, []
    suppressed = [
        name
        for key, names in _GATE_FIELDS
        if any(key in problem for problem in problems)
        for name in names
        if name in properties
    ]
    if not suppressed:
        return schema, []
    return {**schema, "properties": {**properties, **{n: {"type": "null"} for n in suppressed}}}, (
        suppressed
    )


class ScoringService:
    def __init__(
        self,
        primary: Provider,
        limits: Limits,
        *,
        fallback: Provider | None = None,
        fallback_on_unavailable: bool = False,
        prompt_version: str = PROMPT_VERSION,
    ) -> None:
        self._prompt_version = prompt_version
        self._primary = primary
        self._fallback = fallback
        self._fallback_on_unavailable = fallback_on_unavailable
        self._limits = limits
        self._slots = asyncio.Semaphore(limits.max_concurrency)
        self._waiting = 0
        self.stats = {"requests": 0, "fallbacks": 0, "invalid": 0, "busy": 0}

    @property
    def primary(self) -> Provider:
        return self._primary

    async def score(self, request: ModelScoreRequest) -> ModelScoreResponse:
        self.stats["requests"] += 1
        if (
            request.completion_tokens_per_attempt is not None
            or request.input_tokens_per_attempt is not None
        ) and self._primary.identity.kind == "hosted":
            raise Unavailable("unbounded_hosted_cost")
        if request.input_tokens_per_attempt is not None and (
            self._primary.identity.kind != "fixture"
            and not isinstance(self._primary, LlamaCppProvider)
        ):
            raise Unavailable("unbounded_input_tokens")
        messages = render(request, self._prompt_version)
        if sum(len(m["content"]) for m in messages) > self._limits.max_input_chars:
            raise InputTooLarge
        schema = json_schema(request, self._prompt_version)
        started = time.perf_counter()
        attempts: list[Attempt] = []
        usage = Usage()
        unavailable: ProviderError | None = None
        async with self._slot():
            prompt = messages
            attempt_schema = schema
            for number in range(2):  # the first try and exactly one retry on invalid output
                try:
                    judgment, generation = await self._attempt(
                        self._primary, request, prompt, attempt_schema, attempts, retry=number > 0
                    )
                except ProviderError as exc:
                    unavailable = exc
                    break
                usage = _add(usage, generation)
                if judgment is not None:
                    return self._response(judgment, self._primary, usage, started, attempts)
                # Greedy decoding repeats a deterministic mistake, so the retry says what failed.
                prompt = with_correction(messages, attempts[-1].problems)
                attempt_schema, suppressed = constrain_retry_schema(schema, attempts[-1].problems)
                if suppressed:
                    logger.warning(
                        "gate_fields_suppressed_on_retry",
                        extra={
                            "fields": {
                                "run_id": request.run_id,
                                "agent": request.agent,
                                "dimension": request.dimension.value,
                                "suppressed": suppressed,
                            }
                        },
                    )
        reason = (
            f"local model unavailable ({unavailable.code})"
            if unavailable
            else "local model output failed validation twice"
        )
        if self._may_fall_back(request, unavailable):
            assert self._fallback is not None
            self.stats["fallbacks"] += 1
            logger.warning(
                "model_fallback",
                extra={
                    "fields": {
                        "run_id": request.run_id,
                        "agent": request.agent,
                        "dimension": request.dimension.value,
                        "reason": reason,
                    }
                },
            )
            try:
                judgment, generation = await self._attempt(
                    self._fallback, request, messages, schema, attempts
                )
            except ProviderError as exc:
                raise Unavailable(exc.code, attempts) from exc
            usage = _add(usage, generation)
            if judgment is not None:
                return self._response(
                    judgment, self._fallback, usage, started, attempts, fallback_reason=reason
                )
        if unavailable is not None and not any(a.valid is False and not a.error for a in attempts):
            raise Unavailable(unavailable.code, attempts)
        self.stats["invalid"] += 1
        logger.warning(
            "model_output_invalid",
            extra={
                "fields": {
                    "run_id": request.run_id,
                    "agent": request.agent,
                    "dimension": request.dimension.value,
                    # Validator findings only (fixed rule text), never model or evidence text.
                    "problems": [a.problems for a in attempts if a.valid is False],
                }
            },
        )
        raise OutputInvalid(reason, attempts)

    def _may_fall_back(self, request: ModelScoreRequest, unavailable: ProviderError | None) -> bool:
        if (
            self._fallback is None
            or not request.allow_fallback
            or request.completion_tokens_per_attempt is not None
            or request.input_tokens_per_attempt is not None
        ):
            return False
        return unavailable is None or self._fallback_on_unavailable

    async def _attempt(
        self,
        provider: Provider,
        request: ModelScoreRequest,
        messages: list[dict[str, str]],
        schema: dict[str, object],
        attempts: list[Attempt],
        retry: bool = False,
    ) -> tuple[ModelJudgment | None, Generation]:
        started = time.perf_counter()
        began = datetime.now(UTC)
        identity = provider.identity
        fallback_used = provider is self._fallback

        def telemetry(
            outcome: TraceOutcome, generation: Generation | None = None
        ) -> DownstreamAttempt:
            known_tokens = generation is not None and generation.tokens_reported
            return DownstreamAttempt(
                module=TraceModule.MODEL,
                operation="generate_score",
                started_at=began,
                finished_at=max(began, datetime.now(UTC)),
                latency_ms=_ms(started),
                outcome=outcome,
                model=provider.identity.tag,
                fallback_used=fallback_used,
                tokens_in=generation.tokens_in if generation and known_tokens else None,
                tokens_out=generation.tokens_out if generation and known_tokens else None,
                cost_usd=generation.cost_usd
                if generation
                else (None if identity.kind == "hosted" else 0.0),
            )

        try:
            async with asyncio.timeout(self._limits.generation_timeout_seconds):
                generation = await provider.generate(
                    request,
                    messages,
                    dict(schema),
                    min(
                        self._limits.max_output_tokens,
                        request.completion_tokens_per_attempt or self._limits.max_output_tokens,
                    ),
                    temperature=RETRY_TEMPERATURE if retry else 0.0,
                    seed=1 if retry else 0,
                )
        except TimeoutError as exc:
            attempts.append(
                _failed(provider, "generation_timeout", telemetry(TraceOutcome.TIMED_OUT))
            )
            raise ProviderError("generation_timeout") from exc
        except ProviderError as exc:
            outcome = (
                TraceOutcome.TIMED_OUT
                if exc.code in {"runtime_timeout", "hosted_timeout"}
                else TraceOutcome.FAILED
            )
            attempts.append(_failed(provider, exc.code, telemetry(outcome)))
            raise
        if request.input_tokens_per_attempt is not None and (
            not generation.tokens_reported
            or generation.tokens_in > request.input_tokens_per_attempt
            or generation.tokens_out
            > min(
                self._limits.max_output_tokens,
                request.completion_tokens_per_attempt or self._limits.max_output_tokens,
            )
            or generation.cost_usd != 0
        ):
            code = "runtime_budget_accounting_invalid"
            attempts.append(_failed(provider, code, telemetry(TraceOutcome.FAILED, generation)))
            raise ProviderError(code)
        parsed = parse_output(generation.text)
        problems = list(parsed.problems)
        judgment = parsed.judgment
        if judgment is not None:
            problems += check_judgment(
                judgment, request, allow_profile_basis=self._prompt_version == PROMPT_VERSION_V3
            )
        valid = judgment is not None and not problems
        attempts.append(
            Attempt(
                kind=identity.kind,
                model=identity.tag,
                valid=valid,
                problems=[p[:256] for p in problems[:20]],
                latency_ms=_ms(started),
                telemetry=telemetry(
                    TraceOutcome.SUCCEEDED if valid else TraceOutcome.FAILED, generation
                ),
            )
        )
        if not valid or judgment is None:
            return None, generation
        return strip_unrequested(judgment, request), generation

    def _response(
        self,
        judgment: ModelJudgment,
        provider: Provider,
        usage: Usage,
        started: float,
        attempts: list[Attempt],
        *,
        fallback_reason: str | None = None,
    ) -> ModelScoreResponse:
        return ModelScoreResponse(
            judgment=judgment,
            prompt_version=self._prompt_version,
            model=provider.identity,
            usage=usage,
            latency_ms=_ms(started),
            attempts=attempts,
            fallback_used=fallback_reason is not None,
            fallback_reason=fallback_reason,
        )

    def _slot(self) -> "_Slot":
        return _Slot(self)


class _Slot:
    """Acquire a generation slot with a bounded waiting line and a bounded wait."""

    def __init__(self, service: ScoringService) -> None:
        self._service = service

    async def __aenter__(self) -> None:
        service = self._service
        if service._waiting >= service._limits.max_queue + service._limits.max_concurrency:
            service.stats["busy"] += 1
            raise Busy
        service._waiting += 1
        try:
            async with asyncio.timeout(service._limits.queue_timeout_seconds):
                await service._slots.acquire()
        except TimeoutError as exc:
            service._waiting -= 1
            service.stats["busy"] += 1
            raise Busy from exc
        except BaseException:
            service._waiting -= 1
            raise

    async def __aexit__(self, *_: object) -> None:
        self._service._slots.release()
        self._service._waiting -= 1


def _failed(provider: Provider, code: str, telemetry: DownstreamAttempt) -> Attempt:
    return Attempt(
        kind=provider.identity.kind,
        model=provider.identity.tag,
        valid=False,
        latency_ms=telemetry.latency_ms,
        error=code,
        telemetry=telemetry,
    )


def _add(usage: Usage, generation: Generation) -> Usage:
    return Usage(
        tokens_in=usage.tokens_in + generation.tokens_in,
        tokens_out=usage.tokens_out + generation.tokens_out,
        cost_usd=round(usage.cost_usd + generation.cost_usd, 6),
    )


def _ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))
