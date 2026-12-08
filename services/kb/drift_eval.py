"""Measure KB aggregates and reuse the frozen retrieval evaluator."""

import argparse
import json
import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx2
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from services.kb.evaluation import (
    check_freeze,
    evaluate,
    judgment_fingerprint,
    load_benchmark,
    queries_fingerprint,
)
from services.kb.local import DEFAULT_SNAPSHOT, open_knowledge_base
from services.kb.model import MANIFEST
from services.kb.retrieval import RetrievalConfig
from services.kb.snapshot import CARDS_FILE, sha256_file
from shared.drift import compare
from shared.internal import HEADER
from shared.report_files import publish, read_json
from shared.schemas.drift import (
    Baseline,
    Cohort,
    Distribution,
    DriftReport,
    Identity,
    Measurement,
    Metric,
    Observations,
    Threshold,
)
from shared.schemas.kb import Coverage, SearchRequest, SearchResponse

KEYS = {Metric.RECALL: "recall@5", Metric.MRR: "mrr", Metric.NDCG: "ndcg@5"}
Trigger = Literal["ingestion", "scheduled", "manual"]


def identity_digest(*parts: object) -> str:
    return sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def development_reference(path: Path) -> Baseline:
    """Adapt the measured historical ranking reference without inventing additional metrics."""
    raw = json.loads(read_json(path))
    if (
        raw["baseline_kind"] != "development_regression_baseline"
        or raw["evaluation_version"] != 1
        or raw["mode"] != "hybrid_rerank"
        or raw["backend"] != "memory (BM25 + exact cosine) from snapshot"
    ):
        raise ValueError("incompatible historical retrieval reference")
    model = raw["embedding_model"]
    return Baseline.model_validate(
        {
            "kind": "development",
            "observations": {
                "measured_at": raw["measured_at"],
                "identity": {
                    "cohort": "retrieval",
                    "backend": "memory",
                    "snapshot": raw["dataset"]["snapshot_sha256"],
                    "dataset": identity_digest(
                        raw["query_fingerprint"], raw["judgment_fingerprint"]
                    ),
                    "model": identity_digest(
                        model["version"], model["revision"], model["dimension"]
                    ),
                    "retrieval_config": identity_digest(
                        "hybrid_rerank", 5, raw["retrieval_config"]
                    ),
                    "embedding_version": model["version"],
                    "embedding_dimension": model["dimension"],
                },
                "metrics": {
                    metric: {"value": raw[key], "samples": raw["ranking_samples"]}
                    for metric, key in KEYS.items()
                },
            },
        }
    )


def corpus_observations(coverage: Coverage, identity: Identity, now: datetime) -> Observations:
    counts = Distribution.model_validate(coverage.cards_by_source)
    return Observations(
        measured_at=now,
        identity=identity,
        sources=counts,
        metrics={
            Metric.CARDS: Measurement(value=coverage.cards, samples=1),
            Metric.CHUNKS: Measurement(value=coverage.chunks, samples=1),
            Metric.NICHES: Measurement(
                value=coverage.niches, samples=int(coverage.niches is not None)
            ),
            Metric.SOURCES: Measurement(samples=coverage.cards),
            Metric.FRESHNESS: Measurement(
                value=(coverage.cards - coverage.stale_cards) / coverage.cards
                if coverage.cards
                else None,
                samples=coverage.cards,
            ),
        },
    )


@contextmanager
def evaluation_slot(url: str | None) -> Iterator[bool]:
    if not url:
        yield True
        return
    # Use a dedicated non-pooled connection. PostgreSQL releases its lock on worker death.
    engine = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            acquired = connection.scalar(text("SELECT pg_try_advisory_lock(68260413)"))
            connection.commit()
            yield bool(acquired)
    finally:
        engine.dispose()


def _compare(
    observed: Observations,
    directory: Path,
    trigger: Trigger,
    thresholds: dict[Metric, Threshold] | None,
) -> DriftReport:
    path = directory / f"{observed.identity.cohort}.json"
    baseline = Baseline.model_validate_json(read_json(path)) if path.is_file() else None
    return compare(observed, baseline, thresholds).model_copy(update={"trigger": trigger})


def runtime_search_url(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme != "http"
        or url.hostname not in {"127.0.0.1", "::1"}
        or url.username is not None
        or url.password is not None
        or url.path not in {"", "/"}
        or url.query
        or url.fragment
    ):
        raise ValueError("KB runtime evaluation must use a loopback service origin")
    return value.rstrip("/")


def run(
    report_dir: Path,
    baseline_dir: Path,
    queries_path: Path,
    trigger: Trigger,
    thresholds: dict[Metric, Threshold] | None = None,
    stale_days: int = 30,
    min_similarity: float = 0.55,
    measure_only: bool = False,
    *,
    reference: Baseline | None = None,
    runtime_search: str | None = None,
) -> int:
    url = os.environ.get("IDEAXIS_KB_DATABASE_URL")
    with evaluation_slot(url) as acquired, ExitStack() as resources:
        if not acquired:
            return 3
        snapshot = None if url else sha256_file(DEFAULT_SNAPSHOT / CARDS_FILE)
        config = RetrievalConfig(min_similarity=min_similarity)
        if runtime_search is None:
            retriever, store, _ = open_knowledge_base(config=config)
            search_backend = retriever.search
        else:
            from services.kb.pg_store import PgKnowledgeStore

            origin = runtime_search_url(runtime_search)
            token = os.environ.get("IDEAXIS_KB_INTERNAL_TOKEN", "")
            if not url or len(token) < 32:
                raise ValueError("runtime evaluation requires the KB database and internal token")
            store = PgKnowledgeStore.from_url(url)
            resources.callback(store.dispose)
            client = resources.enter_context(
                httpx2.Client(
                    base_url=origin,
                    headers={HEADER: token},
                    timeout=8,
                    trust_env=False,
                    follow_redirects=False,
                )
            )

            def search_backend(request: SearchRequest) -> SearchResponse:
                response = client.post(
                    "/internal/search", json=request.model_dump(mode="json")
                ).raise_for_status()
                return SearchResponse.model_validate_json(response.content)

        if snapshot is not None and snapshot != sha256_file(DEFAULT_SNAPSHOT / CARDS_FILE):
            raise ValueError("snapshot changed during evaluation startup")
        backend: Literal["memory", "pgvector"] = "pgvector" if url else "memory"
        metadata = store.embedding_meta()
        model = (
            identity_digest(MANIFEST.version, MANIFEST.revision, MANIFEST.dimension)
            if metadata
            else None
        )
        embedding_version, embedding_dimension = metadata if metadata else (None, None)
        now = datetime.now(UTC)
        corpus = corpus_observations(
            store.coverage(stale_days),
            Identity(
                cohort=Cohort.CORPUS,
                backend=backend,
                snapshot=snapshot,
                model=model,
                embedding_version=embedding_version,
                embedding_dimension=embedding_dimension,
                freshness_days=stale_days,
            ),
            now,
        )
        if queries_path.stat().st_size > 2_000_000:
            raise ValueError("benchmark exceeds input bound")
        queries = load_benchmark(queries_path)
        check_freeze(queries, queries_path.with_name("FREEZE.md"))
        if len(queries) > 100:
            raise ValueError("query count exceeds evaluation bound")
        citations: set[str] = set()

        def search(request: SearchRequest) -> SearchResponse:
            response = search_backend(request)
            citations.update(hit.evidence_id for hit in response.items[:5])
            return response

        result = evaluate(queries, search, k=5, modes=("hybrid_rerank",))
        citation_ids = sorted(citations)
        resolved = {
            hit.chunk.id
            for offset in range(0, len(citation_ids), 50)
            for hit in store.chunks(citation_ids[offset : offset + 50])
        }
        ranking = result["hybrid_rerank"]
        judged = result["judged_queries"]
        observations = Observations(
            measured_at=now,
            identity=Identity(
                cohort=Cohort.RETRIEVAL,
                retrieval_config=identity_digest("hybrid_rerank", 5, asdict(config)),
                backend=backend,
                snapshot=snapshot,
                dataset=identity_digest(
                    queries_fingerprint(queries),
                    judgment_fingerprint(queries),
                ),
                model=model,
                embedding_version=embedding_version,
                embedding_dimension=embedding_dimension,
            ),
            metrics={
                **{
                    key: Measurement(value=ranking[name], samples=ranking["ranking_samples"])
                    for key, name in KEYS.items()
                },
                Metric.CITATIONS: Measurement(
                    value=len(resolved & citations) / len(citations) if citations else None,
                    samples=len(citations),
                ),
                Metric.COVERAGE: Measurement(
                    value=ranking["covered_queries"] / judged if judged else None,
                    samples=judged,
                ),
            },
        )
        retrieval = (
            compare(observations, reference, thresholds).model_copy(update={"trigger": trigger})
            if reference is not None
            else _compare(observations, baseline_dir, trigger, thresholds)
        )
        reports = [_compare(corpus, baseline_dir, trigger, thresholds), retrieval]
        for report in reports:
            publish(report_dir / f"{report.identity.cohort}.json", report)
        if any(report.state in ("degraded", "shifted") for report in reports):
            return 1
        if not measure_only and reports[1].state != "stable":
            return 4
        return 0


def main() -> int:
    from pydantic import TypeAdapter

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--baselines", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--thresholds", type=Path)
    parser.add_argument("--trigger", choices=("ingestion", "scheduled", "manual"), default="manual")
    parser.add_argument(
        "--stale-days", type=int, default=30, choices=range(1, 3651), metavar="1..3650"
    )
    parser.add_argument("--min-similarity", type=float, default=0.55)
    parser.add_argument("--measure-only", action="store_true")
    parser.add_argument("--development-reference", type=Path)
    parser.add_argument("--runtime-search", help="authenticated running KB on a loopback origin")
    args = parser.parse_args()
    try:
        if not 0 <= args.min_similarity <= 1:
            raise ValueError("invalid similarity threshold")
        thresholds = (
            TypeAdapter(dict[Metric, Threshold]).validate_json(read_json(args.thresholds))
            if args.thresholds
            else None
        )
        return run(
            args.reports,
            args.baselines,
            args.queries,
            args.trigger,
            thresholds,
            args.stale_days,
            args.min_similarity,
            args.measure_only,
            reference=development_reference(args.development_reference)
            if args.development_reference
            else None,
            runtime_search=args.runtime_search,
        )
    except Exception:
        # Do not place SQL connection strings, query text or paths in an evaluation artifact.
        import sys

        print(
            "KB evaluation unavailable. Check approved local data and configuration.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
