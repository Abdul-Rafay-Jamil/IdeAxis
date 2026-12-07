"""Compare typed measurements within their compatible evaluation cohort."""

from fractions import Fraction

from shared.schemas.drift import (
    Baseline,
    Cohort,
    Distribution,
    DriftReport,
    Finding,
    Identity,
    Metric,
    Observations,
    ReportState,
    Threshold,
)

DEFAULTS = {
    Metric.RECALL: Threshold(direction="drop", tolerance=0.02, min_samples=18),
    Metric.MRR: Threshold(direction="drop", tolerance=0.02, min_samples=18),
    Metric.NDCG: Threshold(direction="drop", tolerance=0.02, min_samples=18),
    Metric.COVERAGE: Threshold(direction="drop", tolerance=0.05, min_samples=18),
    Metric.FRESHNESS: Threshold(direction="drop", tolerance=0.10, min_samples=20),
    Metric.CARDS: Threshold(direction="drop", tolerance=0, min_samples=1),
    Metric.CHUNKS: Threshold(direction="drop", tolerance=0, min_samples=1),
    Metric.SOURCES: Threshold(direction="shift", tolerance=0.15, min_samples=20),
    Metric.NICHES: Threshold(direction="drop", tolerance=0, min_samples=1),
    Metric.FAILURES: Threshold(direction="rise", tolerance=0.05, min_samples=20),
    Metric.TIMEOUTS: Threshold(direction="rise", tolerance=0.05, min_samples=20),
    Metric.VERDICTS: Threshold(direction="shift", tolerance=0.15, min_samples=20),
    Metric.CITATIONS: Threshold(direction="drop", tolerance=0.02, min_samples=20),
    Metric.MODEL: Threshold(direction="drop", tolerance=0.05, min_samples=20),
}

METRICS = {
    Cohort.RETRIEVAL: (Metric.RECALL, Metric.MRR, Metric.NDCG, Metric.COVERAGE, Metric.CITATIONS),
    Cohort.CORPUS: (Metric.FRESHNESS, Metric.CARDS, Metric.CHUNKS, Metric.SOURCES, Metric.NICHES),
    Cohort.WORKFLOW: (Metric.FAILURES, Metric.TIMEOUTS, Metric.VERDICTS),
    Cohort.MODEL: (Metric.CITATIONS, Metric.MODEL),
}


def compatible(current: Identity, previous: Identity) -> bool:
    if current.cohort == Cohort.RETRIEVAL and current.retrieval_config is None:
        return False
    if current.cohort in (Cohort.RETRIEVAL, Cohort.MODEL):
        return bool(current.dataset and current.model and current.snapshot and current == previous)
    if current.cohort == Cohort.CORPUS:
        return bool(
            current.model
            and current.freshness_days
            and current.model_copy(update={"snapshot": None})
            == previous.model_copy(update={"snapshot": None})
        )
    return bool(current.dataset and current.window_days and current == previous)


def distance(left: Distribution, right: Distribution, keys: tuple[str, ...]) -> Fraction:
    a = [int(getattr(left, key)) for key in keys]
    b = [int(getattr(right, key)) for key in keys]
    total_a, total_b = sum(a), sum(b)
    return (
        sum(
            (abs(Fraction(x, total_a) - Fraction(y, total_b)) for x, y in zip(a, b, strict=True)),
            Fraction(),
        )
        / 2
    )


def compare(
    current: Observations,
    baseline: Baseline | None,
    thresholds: dict[Metric, Threshold] | None = None,
) -> DriftReport:
    policies = DEFAULTS | (thresholds or {})
    previous = baseline.observations if baseline else None
    findings: dict[Metric, Finding] = {}
    for key in METRICS[current.identity.cohort]:
        rule = policies[key]
        if rule.direction != DEFAULTS[key].direction:
            raise ValueError("metric direction cannot be overridden")
        point = current.metrics.get(key)
        ref = previous.metrics.get(key) if previous else None
        delta: float | None = None
        state: ReportState
        if previous is None:
            state = "missing_baseline"
        elif not compatible(current.identity, previous.identity):
            state = "incompatible"
        elif (
            point is None
            or ref is None
            or (
                key not in (Metric.SOURCES, Metric.VERDICTS)
                and (point.value is None or ref.value is None)
            )
        ):
            state = "unmeasured"
        elif min(point.samples, ref.samples) < rule.min_samples:
            state = "insufficient_samples"
        else:
            if key in (Metric.SOURCES, Metric.VERDICTS):
                is_source = key == Metric.SOURCES
                a = current.sources if is_source else current.verdicts
                b = previous.sources if is_source else previous.verdicts
                names = (
                    ("github", "hackernews", "devto")
                    if is_source
                    else ("go", "pivot", "no_go", "insufficient_evidence")
                )
                if (
                    a is None
                    or b is None
                    or not all(sum(getattr(item, name) for name in names) for item in (a, b))
                ):
                    findings[key] = Finding(state="unmeasured", current=point, baseline=ref)
                    continue
                change = distance(a, b, names)
            else:
                assert point.value is not None and ref.value is not None
                change = Fraction(str(point.value)) - Fraction(str(ref.value))
            delta = float(change)
            adverse = {"drop": -change, "rise": change, "shift": abs(change)}[rule.direction]
            state = "stable"
            if adverse > Fraction(str(rule.tolerance)):
                state = "shifted" if rule.direction == "shift" else "degraded"
        findings[key] = Finding(
            state=state, current=point, baseline=ref, threshold=rule, delta=delta
        )
    states = {finding.state for finding in findings.values()}
    order: tuple[ReportState, ...] = (
        "degraded",
        "shifted",
        "incompatible",
        "missing_baseline",
        "insufficient_samples",
        "unmeasured",
        "stable",
    )
    return DriftReport(
        state=next(state for state in order if state in states),
        baseline_kind=baseline.kind if baseline else None,
        measured_at=current.measured_at,
        identity=current.identity,
        baseline_identity=previous.identity if previous else None,
        findings=findings,
        sources=current.sources,
        verdicts=current.verdicts,
    )
