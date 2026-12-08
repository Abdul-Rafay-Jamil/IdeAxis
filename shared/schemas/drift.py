"""Versioned aggregate-only evaluation inputs and dashboard reports."""

from enum import StrEnum
from typing import Literal, Self

from pydantic import AwareDatetime, model_validator

from shared.schemas.common import (
    Contract,
    Count,
    NonNegative,
    PositiveInt,
    Probability,
    V1Contract,
    VersionTag,
)
from shared.schemas.replay import Digest


class Metric(StrEnum):
    RECALL = "recall_at_5"
    MRR = "mrr"
    NDCG = "ndcg_at_5"
    COVERAGE = "retrieval_coverage"
    FRESHNESS = "fresh_card_share"
    CARDS = "cards"
    CHUNKS = "chunks"
    SOURCES = "source_distribution"
    NICHES = "niche_coverage"
    FAILURES = "workflow_failure_rate"
    TIMEOUTS = "workflow_timeout_rate"
    VERDICTS = "verdict_distribution"
    CITATIONS = "citation_valid_rate"
    MODEL = "model_valid_rate"


class Cohort(StrEnum):
    RETRIEVAL = "retrieval"
    CORPUS = "corpus"
    WORKFLOW = "workflow"
    MODEL = "model"


class Identity(Contract):
    cohort: Cohort
    version: PositiveInt = 1
    backend: Literal["memory", "pgvector", "m2", "fixtures", "offline"]
    dataset: Digest | None = None
    snapshot: Digest | None = None
    model: Digest | None = None
    retrieval_config: Digest | None = None
    embedding_version: VersionTag | None = None
    embedding_dimension: PositiveInt | None = None
    window_days: PositiveInt | None = None
    freshness_days: PositiveInt | None = None


class Measurement(Contract):
    value: NonNegative | None = None
    samples: Count = 0


class Distribution(Contract):
    github: Count = 0
    hackernews: Count = 0
    devto: Count = 0
    go: Count = 0
    pivot: Count = 0
    no_go: Count = 0
    insufficient_evidence: Count = 0


class Observations(V1Contract):
    identity: Identity
    measured_at: AwareDatetime
    metrics: dict[Metric, Measurement]
    sources: Distribution | None = None
    verdicts: Distribution | None = None

    @model_validator(mode="after")
    def check_values(self) -> Self:
        for key, point in self.metrics.items():
            if point.value is not None and key not in (Metric.CARDS, Metric.CHUNKS, Metric.NICHES):
                if point.value > 1:
                    raise ValueError("rate must be in [0, 1]")
        return self


class Baseline(V1Contract):
    kind: Literal["development", "final_approved"]
    approval_sha256: Digest | None = None
    observations: Observations

    @model_validator(mode="after")
    def approved(self) -> Self:
        if (self.kind == "final_approved") != (self.approval_sha256 is not None):
            raise ValueError("final baseline requires an approval artifact digest")
        return self


class Threshold(Contract):
    direction: Literal["drop", "rise", "shift"]
    tolerance: NonNegative
    min_samples: PositiveInt


ReportState = Literal[
    "stable",
    "degraded",
    "shifted",
    "missing_baseline",
    "incompatible",
    "insufficient_samples",
    "unmeasured",
    "evaluation_failed",
]


class Finding(Contract):
    state: ReportState
    current: Measurement | None = None
    baseline: Measurement | None = None
    threshold: Threshold | None = None
    delta: float | None = None


class DriftReport(V1Contract):
    kind: Literal["drift"] = "drift"
    state: ReportState
    baseline_kind: Literal["development", "final_approved"] | None = None
    measured_at: AwareDatetime
    identity: Identity
    baseline_identity: Identity | None = None
    findings: dict[Metric, Finding] = {}
    sources: Distribution | None = None
    verdicts: Distribution | None = None
    trigger: Literal["ingestion", "scheduled", "manual"] = "manual"
    error: Literal["evaluator_failed", "evaluator_timeout", "publication_failed"] | None = None


class SuiteSummary(Contract):
    state: Literal["passed", "failed", "unavailable"]
    passed: Count | None = None
    failed: Count | None = None


class VerdictReference(Contract):
    state: Literal["measured", "unavailable"]
    tuning_inputs: Count
    holdout_inputs: Count
    baseline_holdout_accuracy: Probability | None = None
    selected_holdout_accuracy: Probability | None = None


class RetrievalReference(Contract):
    query_fingerprint: Digest
    recall_at_5: Probability
    mrr: Probability
    ndcg_at_5: Probability


class EvaluationSummary(V1Contract):
    kind: Literal["evaluation"] = "evaluation"
    measured_at: AwareDatetime
    mode: Literal["development", "final"]
    state: Literal["passed", "failed", "unavailable"]
    behavior: SuiteSummary
    retrieval: SuiteSummary
    replay: SuiteSummary
    drift: SuiteSummary
    verdict_reference: VerdictReference | None = None
    retrieval_reference: RetrievalReference | None = None


class OperatorReports(V1Contract):
    ingestion_status: DriftReport | None = None
    retrieval: DriftReport | None = None
    corpus: DriftReport | None = None
    workflow: DriftReport | None = None
    model: DriftReport | None = None
    evaluation: EvaluationSummary | None = None
