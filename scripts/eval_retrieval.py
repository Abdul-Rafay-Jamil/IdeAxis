"""Measure retrieval quality on the human benchmark and enforce the regression gate.

    python -m scripts.eval_retrieval                       # print metrics, save eval/results/
    python -m scripts.eval_retrieval --report FILE.md      # also write a Markdown report
    python -m scripts.eval_retrieval --write-baseline      # record a development baseline
    python -m scripts.eval_retrieval --gate                # exit 1 if hybrid_rerank regresses

The gate compares Recall@5 and MRR of ``hybrid_rerank`` with ``eval/retrieval/baseline.json``
(tolerance 0.02) and also requires the same frozen query fingerprint, dataset snapshot and
embedding model. A baseline marked as a development baseline never claims to be the final,
fully human-evaluated one. Without human judgments there is nothing to measure, and the
script says so instead of reporting a number.
"""

import argparse
import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.kb.evaluation import (
    MODES,
    check_freeze,
    evaluate,
    judgment_fingerprint,
    load_benchmark,
    queries_fingerprint,
)
from services.kb.local import DEFAULT_SNAPSHOT, open_knowledge_base
from services.kb.model import MANIFEST
from services.kb.retrieval import RetrievalConfig

ROOT = Path(__file__).resolve().parents[1]
GATED = ("recall@5", "mrr")
METRICS = ("recall@5", "mrr", "ndcg@5")
LIMITATIONS = [
    "First-pass grades were AI-assisted and then corrected by the developers; independent human "
    "grading is limited to a 10-row cross-review (8/10 exact, 9/10 relevant-or-not agreement).",
    "Only 20 queries (18 judged for ranking, 2 expected-empty), so differences between modes of "
    "a few points are not statistically meaningful.",
    "Candidates were pooled from the four systems under test. Cards that none of them returned "
    "and that nobody reviewed count as not relevant, so recall is measured against the judged "
    "pool and is not corpus-level recall.",
    "100 extra candidates from deeper searches were prepared but have not been human-judged.",
    "Measured on the in-memory backend (BM25 and exact cosine over the snapshot). Deployed "
    "PostgreSQL full-text and pgvector HNSW rankings can differ and are not covered.",
]


def dataset_identity(snapshot: Path = DEFAULT_SNAPSHOT) -> dict[str, Any]:
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    return {
        "snapshot_sha256": manifest["snapshot_sha256"],
        "cards": manifest["cards"],
        "chunks": manifest["chunks"],
        "embedding_model": manifest["embedding_model"],
    }


def fmt(value: object) -> str:
    return "n/a" if value is None else f"{value:.3f}" if isinstance(value, float) else str(value)


def report_lines(results: dict[str, Any], queries_by_id: dict[str, Any]) -> list[str]:
    lines = [
        "# Retrieval evaluation results (development evaluation)",
        "",
        f"Measured {results['measured_at']} on `{results['backend']}`. {results['judged_queries']}"
        f" judged queries and {results['empty_queries']} expected-empty queries. Means are over"
        " judged queries that have at least one relevant card. See"
        " [METHODOLOGY.md](METHODOLOGY.md) for how the grades were produced and their limits.",
        "",
        "## Overall",
        "",
        "| Mode | Recall@5 | MRR | nDCG@5 | Abstains on expected-empty | Filter violations |"
        " Latency median / p95 (ms) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for mode in MODES:
        m = results[mode]
        lines.append(
            f"| {mode} | {fmt(m['recall@5'])} | {fmt(m['mrr'])} | {fmt(m['ndcg@5'])} | "
            f"{fmt(m['abstention_accuracy'])} | {m['filter_violations']} | "
            f"{m['latency_ms']['median']} / {m['latency_ms']['p95']} |"
        )
    lines += ["", "## Best mode per metric", ""]
    for metric in METRICS:
        best = max(results[m][metric] or 0 for m in MODES)
        winners = [m for m in MODES if (results[m][metric] or 0) == best]
        lines.append(f"- **{metric}**: {', '.join(winners)} ({fmt(best)})")
    lines += ["", "## Per query", ""]
    for metric in METRICS:
        lines += [f"### {metric}", "", "| Query | Relevant cards | " + " | ".join(MODES) + " |"]
        lines.append("| --- | --- | " + " | ".join("---" for _ in MODES) + " |")
        for qid in results["hybrid_rerank"]["per_query"]:
            first = results["hybrid_rerank"]["per_query"][qid]
            cells = [fmt(results[m]["per_query"][qid][metric]) for m in MODES]
            filters = queries_by_id[qid].filters.model_dump(exclude_defaults=True)
            tag = " (filtered)" if filters else ""
            lines.append(f"| {qid}{tag} | {first['relevant_cards']} | " + " | ".join(cells) + " |")
        lines.append("")
    lines += ["## Expected-empty queries (cards returned; 0 means the mode abstained)", ""]
    lines += [
        "| Query | " + " | ".join(MODES) + " |",
        "| --- | " + " | ".join("---" for _ in MODES) + " |",
    ]
    for qid in results["hybrid_rerank"]["expected_empty"]:
        cells = [str(results[m]["expected_empty"][qid]["returned"]) for m in MODES]
        lines.append(f"| {qid} | " + " | ".join(cells) + " |")
    lines += ["", "## Limitations", ""] + [f"- {item}" for item in LIMITATIONS]
    return lines


def baseline_mismatches(
    baseline: dict[str, Any],
    *,
    query_fingerprint: str,
    judgments: str,
    snapshot: dict[str, Any] | None,
    backend: str,
    config: RetrievalConfig,
) -> list[str]:
    expected = {
        "query fingerprint": ("query_fingerprint", query_fingerprint),
        "judged pool": ("judgment_fingerprint", judgments),
        "backend": ("backend", backend),
        "evaluation version": ("evaluation_version", 1),
        "retrieval mode": ("mode", "hybrid_rerank"),
        "retrieval configuration": ("retrieval_config", asdict(config)),
        "embedding model": (
            "embedding_model",
            {
                "version": MANIFEST.version,
                "revision": MANIFEST.revision,
                "dimension": MANIFEST.dimension,
            },
        ),
    }
    differences = [label for label, (key, value) in expected.items() if baseline.get(key) != value]
    if snapshot is None or baseline.get("dataset") != snapshot:
        differences.append("dataset snapshot")
    return differences


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=ROOT / "eval/retrieval/queries.human.yaml")
    parser.add_argument("--baseline", type=Path, default=ROOT / "eval/retrieval/baseline.json")
    parser.add_argument("--report", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--write-baseline", action="store_true")
    action.add_argument("--gate", action="store_true")
    parser.add_argument("--tolerance", type=float, default=0.02)
    args = parser.parse_args()
    if not 0 <= args.tolerance <= 1:
        parser.error("tolerance must be between zero and one")
    baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.gate else None
    if baseline is not None and args.tolerance > baseline["acceptance"]["tolerance"]:
        print("GATE INVALID: requested tolerance exceeds the baseline policy")
        return 1
    queries = load_benchmark(args.queries)
    check_freeze(queries, args.queries.with_name("FREEZE.md"))
    judged = [q for q in queries if q.judgments or q.expect_empty]
    if len(judged) < 20:
        print(
            f"Only {len(judged)} judged human queries (20 required). "
            "No metrics reported until the human benchmark is complete.",
            file=sys.stderr,
        )
        return 2
    config = RetrievalConfig()
    retriever, _, backend = open_knowledge_base(config=config)
    results = evaluate(queries, retriever.search, k=5)
    snapshot = dataset_identity() if backend.startswith("memory") else None
    results["backend"] = backend
    results["dataset"] = snapshot
    results["query_fingerprint"] = queries_fingerprint(queries)
    results["evaluation_version"] = 1
    results["judgment_fingerprint"] = judgment_fingerprint(queries)
    results["retrieval_config"] = asdict(config)
    results["measured_at"] = datetime.now(UTC).isoformat()
    results["authors"] = sorted({q.author for q in queries})
    queries_by_id = {q.id: q for q in queries}
    print(
        f"backend: {backend}; judged={results['judged_queries']} empty={results['empty_queries']}"
    )
    print(f"{'mode':<14} {'recall@5':>9} {'mrr':>7} {'ndcg@5':>8} {'abstain':>8} {'viol':>5}")
    for mode in MODES:
        m = results[mode]
        print(
            f"{mode:<14} {fmt(m['recall@5']):>9} {fmt(m['mrr']):>7} {fmt(m['ndcg@5']):>8} "
            f"{fmt(m['abstention_accuracy']):>8} {m['filter_violations']:>5}"
        )
    out = ROOT / "eval/results"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (out / f"retrieval-{stamp}.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    if args.report:
        args.report.write_text(
            "\n".join(report_lines(results, queries_by_id)) + "\n", encoding="utf-8"
        )
        print(f"report written to {args.report}")
    current = {key: results["hybrid_rerank"][key] for key in GATED}
    fingerprint = queries_fingerprint(queries)
    if args.write_baseline:
        if snapshot is None:
            print("A pinned snapshot is required to write this baseline.", file=sys.stderr)
            return 2
        baseline = {
            "evaluation_version": 1,
            "baseline_kind": "development_regression_baseline",
            "final_human_evaluation_complete": False,
            "why_not_final": "First-pass grades were AI-assisted; independent human grading is a "
            "10-row cross-review; extra candidates are unjudged. See METHODOLOGY.md.",
            "mode": "hybrid_rerank",
            **{key: current[key] for key in GATED},
            "ndcg@5": results["hybrid_rerank"]["ndcg@5"],
            "acceptance": {
                "tolerance": args.tolerance,
                "gated_metrics": list(GATED),
                "rule": "fail if a gated metric is below baseline minus tolerance",
            },  # fmt: skip
            "query_fingerprint": fingerprint,
            "judgment_fingerprint": results["judgment_fingerprint"],
            "dataset": snapshot,
            "embedding_model": {
                "version": MANIFEST.version,
                "revision": MANIFEST.revision,
                "dimension": MANIFEST.dimension,
            },  # fmt: skip
            "retrieval_config": asdict(RetrievalConfig()),
            "reference_metrics": {
                mode: {metric: results[mode][metric] for metric in METRICS} for mode in MODES
            },
            "judged_queries": results["judged_queries"],
            "expected_empty_queries": results["empty_queries"],
            "backend": backend,
            "measured_at": results["measured_at"],
            "limitations": LIMITATIONS,
        }
        args.baseline.write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
        print(f"baseline written to {args.baseline} ({baseline['baseline_kind']})")
    if baseline is not None:
        drift = baseline_mismatches(
            baseline,
            query_fingerprint=fingerprint,
            judgments=results["judgment_fingerprint"],
            snapshot=snapshot,
            backend=backend,
            config=config,
        )
        if drift:
            print(f"GATE INVALID: baseline was recorded for a different {', '.join(drift)}")
            return 1
        failed = [
            k
            for k in GATED
            if current[k] is None
            or baseline[k] is None
            or current[k] < baseline[k] - args.tolerance
        ]
        if failed:
            print(f"REGRESSION in {', '.join(failed)}: {current} vs baseline {baseline}")
            return 1
        print(f"gate passed: {current} vs baseline ({baseline['baseline_kind']})")
        if not baseline.get("final_human_evaluation_complete"):
            print("note: this is a development baseline, not a final human-evaluated baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
