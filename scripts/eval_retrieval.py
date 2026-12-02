"""Measure retrieval quality on the human benchmark and enforce the regression gate.

    python -m scripts.eval_retrieval                     # print metrics, save eval/results/
    python -m scripts.eval_retrieval --write-baseline    # record the accepted baseline
    python -m scripts.eval_retrieval --gate              # exit 1 if hybrid_rerank regresses

The gate compares Recall@5 and MRR of ``hybrid_rerank`` with ``eval/retrieval/baseline.json``
and allows a small tolerance. Without human judgments there is nothing to measure, and the
script says so instead of reporting a number.
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from services.kb.evaluation import MODES, check_freeze, evaluate, load_benchmark
from services.kb.local import open_knowledge_base

ROOT = Path(__file__).resolve().parents[1]
GATED = ("recall@5", "mrr")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=ROOT / "eval/retrieval/queries.human.yaml")
    parser.add_argument("--baseline", type=Path, default=ROOT / "eval/retrieval/baseline.json")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--tolerance", type=float, default=0.02)
    args = parser.parse_args()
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
    retriever, _, backend = open_knowledge_base()
    results = evaluate(queries, retriever.search, k=5)
    results["backend"] = backend
    results["measured_at"] = datetime.now(UTC).isoformat()
    results["authors"] = sorted({q.author for q in queries})
    print(
        f"backend: {backend}; judged={results['judged_queries']} empty={results['empty_queries']}"
    )
    print(f"{'mode':<14} {'recall@5':>9} {'mrr':>7} {'ndcg@5':>8} {'abstain':>8}")
    for mode in MODES:
        m = results[mode]
        print(
            f"{mode:<14} {m['recall@5']!s:>9} {m['mrr']!s:>7} {m['ndcg@5']!s:>8} "
            f"{m['abstention_accuracy']!s:>8}"
        )
    out = ROOT / "eval/results"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (out / f"retrieval-{stamp}.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    current = {key: results["hybrid_rerank"][key] for key in GATED}
    if args.write_baseline:
        baseline = {"mode": "hybrid_rerank", **current, "backend": backend,
                    "measured_at": results["measured_at"]}  # fmt: skip
        args.baseline.write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
        print(f"baseline written to {args.baseline}")
    if args.gate:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        failed = [k for k in GATED if (current[k] or 0) < baseline[k] - args.tolerance]
        if failed:
            print(f"REGRESSION in {', '.join(failed)}: {current} vs baseline {baseline}")
            return 1
        print(f"gate passed: {current} vs baseline {baseline}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
