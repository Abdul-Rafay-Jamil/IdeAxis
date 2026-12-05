"""M9 to M10 contracts: one rubric-scored dimension per call (Guide section 3, ``POST /score``).

M9 decides what to ask (dimension, rubric, evidence, computed features). M10 owns the prompt
template, runs a model and returns a ``ModelJudgment`` that has passed the deterministic checks
in ``shared.inference_checks``. The judgment is evidence-backed model output, never a verdict:
only M11 computes the verdict.

Every response names the model that produced it, including its kind. ``fixture`` responses are
deterministic test output and are never presented as inference.
"""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from shared.schemas.common import (
    CitationId,
    Contract,
    Count,
    Identifier,
    NonNegative,
    ShortText,
    Text,
    V1Contract,
    VersionTag,
)
from shared.schemas.ideas import StudentProfile
from shared.schemas.runs import DownstreamAttempt
from shared.schemas.verdict import Dimension

InferenceKind = Literal["pretrained", "finetuned", "hosted", "fixture"]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]

MAX_EVIDENCE = 12
MAX_CITATIONS = 6
MAX_REASON_CHARS = 600
MAX_QUOTE_CHARS = 700
MAX_BUILD_HOURS = 20_000.0


Basis = Literal["evidence", "profile"]


class Extra(StrEnum):
    """Additional outputs a dimension call must return for M11's hard gates."""

    BUILD_HOURS = "estimated_build_hours"  # feasibility gate
    BLOCKER = "legal_or_safety_blocker"  # risk gate
    DUPLICATE = "duplicate_product"  # duplicate gate


class Rubric(Contract):
    """A versioned rubric (``rubrics/<dimension>.yaml``) as sent to the model."""

    dimension: Dimension
    version: VersionTag  # e.g. "demand_pain@v1"
    question: Text
    anchors: dict[Literal["0", "1", "2", "3", "4", "5"], Text]
    guidance: Annotated[list[ShortText], Field(max_length=12)] = []


class ModelEvidence(Contract):
    """Evidence as the model sees it. The quote is untrusted data, never instructions."""

    evidence_id: CitationId
    source: Identifier
    quote: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUOTE_CHARS)
    ]


class ModelScoreRequest(V1Contract):
    run_id: Identifier
    agent: Identifier
    dimension: Dimension
    rubric: Rubric
    idea_text: Text
    profile: StudentProfile
    features: dict[Identifier, float]
    evidence: Annotated[list[ModelEvidence], Field(max_length=MAX_EVIDENCE)]
    extras: list[Extra] = []
    allow_fallback: bool = True
    completion_tokens_per_attempt: Annotated[int, Field(strict=True, ge=1, le=2048)] | None = None
    input_tokens_per_attempt: Annotated[int, Field(strict=True, ge=1, le=65536)] | None = None


class ModelJudgment(Contract):
    """The JSON object the model must produce. Context checks live in ``inference_checks``."""

    abstain: bool
    score: Annotated[float, Field(ge=0, le=5)] | None = None
    confidence: Annotated[float, Field(ge=0, le=1)] | None = None
    evidence_ids: Annotated[list[str], Field(max_length=MAX_CITATIONS)] = []
    # "profile": a feasibility score taken from the student profile alone, with no external
    # evidence id (prompt v3). Never counted as evidence by M11. Absent means "evidence".
    basis: Basis = "evidence"
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_REASON_CHARS)
    ]
    estimated_build_hours: Annotated[float, Field(ge=0, le=MAX_BUILD_HOURS)] | None = None
    legal_or_safety_blocker: ShortText | None = None
    duplicate_product: ShortText | None = None
    duplicate_evidence_id: str | None = None


class ModelIdentity(V1Contract):
    """Which model produced a judgment. ``tag`` is copied into ``DimensionScore.model``."""

    tag: VersionTag  # "m10-<kind>:<name>@<revision12>"
    kind: InferenceKind
    name: Identifier
    base_model: ShortText
    revision: ShortText
    artifact: ShortText
    artifact_sha256: Sha256 | None = None
    runtime: ShortText
    license: ShortText


class Usage(Contract):
    tokens_in: Count = 0
    tokens_out: Count = 0
    cost_usd: NonNegative = 0.0


class Attempt(Contract):
    kind: InferenceKind
    model: VersionTag
    valid: bool
    problems: Annotated[list[ShortText], Field(max_length=20)] = []
    latency_ms: Count
    error: Identifier | None = None
    telemetry: DownstreamAttempt | None = None


class ModelScoreResponse(V1Contract):
    judgment: ModelJudgment
    prompt_version: VersionTag | None = None  # additive: absent on responses from before v3
    model: ModelIdentity
    usage: Usage
    latency_ms: Count
    attempts: Annotated[list[Attempt], Field(min_length=1, max_length=4)]
    fallback_used: bool = False
    fallback_reason: Text | None = None


class ScoringUsage(Contract):
    """Optional accounting an M9 agent reports to M3 alongside its ``ScoringResponse``."""

    model_calls: Count = 0
    fallbacks: Count = 0
    tokens_in: Count = 0
    tokens_out: Count = 0
    cost_usd: NonNegative = 0.0
    models: Annotated[list[VersionTag], Field(max_length=8)] = []
    attempt_reports: Annotated[list[DownstreamAttempt], Field(max_length=16)] = []
    incomplete: bool = False
    prompt_version: VersionTag | None = None


def model_tag(kind: InferenceKind, name: str, revision: str) -> str:
    return f"m10-{kind}:{name}@{revision[:12]}"


class ChatMessage(Contract):
    role: Literal["system", "user"]
    content: Annotated[str, StringConstraints(min_length=1, max_length=60_000)]


class HostedInferenceRequest(V1Contract):
    """M10 to M5: one chat completion on the configured hosted model. M5 holds the API key."""

    messages: Annotated[list[ChatMessage], Field(min_length=1, max_length=4)]
    max_tokens: Annotated[int, Field(strict=True, ge=16, le=8192)]  # was 2048; widened (D6)
    json_schema: dict[str, object] | None = None


class HostedInferenceResponse(V1Contract):
    content: Annotated[str, StringConstraints(max_length=20_000)]
    model: ShortText
    host: ShortText
    usage: Usage


class HostedIdentity(V1Contract):
    enabled: bool
    host: ShortText | None = None
    model: ShortText | None = None
