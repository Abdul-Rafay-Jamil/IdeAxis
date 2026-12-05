"""M10 benchmark metrics: one definition used by the Kaggle notebook and by local re-analysis.

The notebook imports ``assess`` and ``summarise`` from the private bundle, so a Kaggle run and a
local re-analysis of its raw outputs compute every number the same way. Locally:

    python -m scripts.m10_benchmark_report --raw E:/.../raw-<stamp>.jsonl \
        --bundle E:/.../ideaxis-m10-bundle.zip --out evidence/m10/benchmark-<stamp>-analysis.json

The raw file holds model text that quotes third-party evidence and stays outside Git. The
report this tool writes holds only counts, rates and the request keys' dimensions, so it may be
committed. Only ``shared`` is imported, because the bundle ships ``shared`` and this file only.

Metric definitions (schema ``ideaxis.m10.benchmark/2``):

* ``valid_json_rate`` / ``schema_valid_rate`` / ``checks_pass_rate``: share of ALL requests.
  Valid JSON means the whole output is one bare JSON object, as M10 requires.
* ``parseable_rate``: share of requests whose output is a JSON object once a surrounding code
  fence is removed. Citation and score metrics below use these parseable outputs, so a failure
  of one kind does not hide a failure of another.
* ``unsupplied_id_row_rate``: parseable outputs citing at least one id that was not supplied,
  over parseable outputs. ``real_id_share``: supplied ids over all cited ids (Guide 6.3).
* ``legacy_fabricated_id_rate``: the batch-5A notebook definition, kept for comparison: outputs
  that passed the schema AND cited an unsupplied id, over ALL requests. It undercounts, because
  outputs that failed the schema (for example by citing too many ids) were never examined.
"""

import argparse
import hashlib
import json
import math
import re
import statistics
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from shared.inference_checks import check_judgment, parse_output
from shared.schemas.inference import MAX_CITATIONS, ModelScoreRequest

SCHEMA = "ideaxis.m10.benchmark/2"
_FENCE = re.compile(r"^```[a-zA-Z]*\s*(.*?)\s*```$", re.S)
OUTCOMES = ("pass", "checks_failed", "schema_invalid", "invalid_json", "truncated")


def request_key(request: ModelScoreRequest) -> str:
    """Stable identity of one exact request (idea, dimension, rubric, evidence, profile)."""
    canonical = json.dumps(request.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def _loose_object(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    match = _FENCE.match(stripped)
    try:
        data = json.loads(match.group(1) if match else stripped)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def assess(
    request: ModelScoreRequest,
    text: str,
    tokens_out: int,
    max_new_tokens: int,
    prompt_version: str = "m10-prompt@v2",
) -> dict[str, Any]:
    """Every check M10 runs, plus diagnostics that explain a failure. No text is copied."""
    parsed = parse_output(text)
    loose = _loose_object(text)
    supplied = [e.evidence_id for e in request.evidence]
    row: dict[str, Any] = {
        "valid_json": parsed.valid_json,
        "schema_valid": parsed.judgment is not None,
        "checks_pass": False,
        "parse_problems": parsed.problems,
        "check_problems": [],
        "parseable": loose is not None,
        "fenced": loose is not None and bool(_FENCE.match(text.strip())),
        "truncated": tokens_out >= max_new_tokens and loose is None,
        "evidence_supplied": len(supplied),
    }
    if parsed.judgment is not None:
        problems = check_judgment(
            parsed.judgment, request, allow_profile_basis=prompt_version == "m10-prompt@v3"
        )
        row["profile_basis"] = parsed.judgment.basis == "profile"
        row["check_problems"] = problems
        row["checks_pass"] = not problems
    if loose is None:
        row["outcome"] = "truncated" if row["truncated"] else "invalid_json"
        return row
    raw_ids = loose.get("evidence_ids")
    ids = [str(i) for i in raw_ids] if isinstance(raw_ids, list) else []
    unsupplied = [i for i in ids if i not in supplied]
    suffix_dropped = [i for i in unsupplied if any(s.startswith(f"{i}#") for s in supplied)]
    score = _number(loose.get("score"))
    row |= {
        "abstain": loose.get("abstain") is True,
        "score": score,
        "confidence": _number(loose.get("confidence")),
        "cited": len(ids),
        "cited_supplied": len(ids) - len(unsupplied),
        "unsupplied_ids": len(unsupplied),
        "unsupplied_suffix_dropped": len(suffix_dropped),
        "over_citation_cap": len(ids) > MAX_CITATIONS,
        "cited_every_supplied": bool(supplied) and set(supplied) <= set(ids),
        "named_blocker": bool(loose.get("legal_or_safety_blocker")),
        "named_duplicate": bool(loose.get("duplicate_product")),
        # The batch-5A definition: only outputs that passed the schema were examined.
        "legacy_fabricated": parsed.judgment is not None and bool(unsupplied),
    }
    if row["checks_pass"]:
        row["outcome"] = "pass"
    elif row["schema_valid"]:
        row["outcome"] = "checks_failed"
    else:
        row["outcome"] = "schema_invalid" if parsed.valid_json else "invalid_json"
    return row


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _nearest_rank(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(q * len(ordered)) - 1)], 3)


def _ratio(part: int, whole: int) -> dict[str, Any]:
    """A count with its denominator, so a rate is never shown without what it was divided by."""
    return {"n": part, "of": whole, "rate": _rate(part, whole)}


def human_reference(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Numeric-score and abstention performance against the human reference, kept apart.

    Numeric score: over requests whose reference is a score. The model either gave a schema-valid
    score (MAE denominator), abstained, or produced nothing usable; the latter two are counted,
    not dropped. Abstention: over requests whose output could be read at all.
    """
    targeted = [r for r in rows if isinstance(r.get("target"), dict)]
    if not targeted:
        return None
    human_scores = [r for r in targeted if not r["target"].get("abstain")]
    human_abstains = [r for r in targeted if r["target"].get("abstain")]
    scored = [
        r for r in human_scores
        if r["schema_valid"] and not r.get("abstain") and r.get("score") is not None
        and r["target"].get("score") is not None
    ]  # fmt: skip
    errors = [float(r["score"]) - float(r["target"]["score"]) for r in scored]
    readable = [r for r in targeted if r.get("parseable")]
    readable_human_scores = [r for r in readable if not r["target"].get("abstain")]
    readable_human_abstains = [r for r in readable if r["target"].get("abstain")]
    return {
        "reference_rows": len(targeted),
        "reference_blind_rows": sum(bool(r["target"].get("blind")) for r in targeted),
        "numeric": {
            "human_score_rows": len(human_scores),
            "model_scored_schema_valid": _ratio(len(scored), len(human_scores)),
            "model_abstained": _ratio(
                sum(1 for r in readable_human_scores if r.get("abstain")), len(human_scores)
            ),
            "no_usable_output": _ratio(
                sum(1 for r in human_scores if not r.get("parseable")), len(human_scores)
            ),
            "mae": round(statistics.mean(abs(e) for e in errors), 3) if errors else None,
            "mae_rows": len(scored),
            "mean_signed_error": round(statistics.mean(errors), 3) if errors else None,
            "within_1_of_scored": _ratio(sum(abs(e) <= 1 for e in errors), len(scored)),
            "within_1_of_all_human_score_rows": _ratio(
                sum(abs(e) <= 1 for e in errors), len(human_scores)
            ),
        },
        "abstention": {
            "human_abstain_rows": len(human_abstains),
            "readable_rows": len(readable),
            "unreadable_rows": len(targeted) - len(readable),
            "agreement": _ratio(
                sum(bool(r.get("abstain")) == bool(r["target"].get("abstain")) for r in readable),
                len(readable),
            ),
            "human_abstains_the_model_abstained_on": _ratio(
                sum(bool(r.get("abstain")) for r in readable_human_abstains),
                len(readable_human_abstains),
            ),
            "model_abstained_where_human_scored": _ratio(
                sum(bool(r.get("abstain")) for r in readable_human_scores),
                len(readable_human_scores),
            ),
        },
    }


def summarise(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate assessed rows of ONE candidate. Rows may carry ``target`` (human label)."""
    n = len(rows)
    parseable = [r for r in rows if r.get("parseable")]
    cited = sum(r.get("cited", 0) for r in parseable)
    supplied_cited = sum(r.get("cited_supplied", 0) for r in parseable)
    unsupplied = sum(r.get("unsupplied_ids", 0) for r in parseable)
    scored = [r for r in parseable if r.get("score") is not None]
    confident = [r["confidence"] for r in parseable if r.get("confidence") is not None]
    seconds = [float(r["seconds"]) for r in rows if "seconds" in r]
    labelled = [
        r for r in rows
        if isinstance(r.get("target"), dict) and r["schema_valid"] and r.get("score") is not None
        and r["target"].get("score") is not None
    ]  # fmt: skip
    errors = [abs(float(r["score"]) - float(r["target"]["score"])) for r in labelled]
    targeted = [r for r in parseable if isinstance(r.get("target"), dict)]
    abstain_match = sum(
        bool(r.get("abstain")) == bool(r["target"].get("abstain")) for r in targeted
    )
    peaks = [r.get("peak_gpu_gib") or r.get("peak_gib") for r in rows]
    gpu_peaks = [float(p) for p in peaks if p is not None]
    cpu_peaks = [float(r["peak_rss_gib"]) for r in rows if r.get("peak_rss_gib") is not None]
    no_evidence = [r for r in parseable if r.get("evidence_supplied") == 0]
    return {
        "requests": n,
        "valid_json_rate": _rate(sum(bool(r["valid_json"]) for r in rows), n),
        "schema_valid_rate": _rate(sum(bool(r["schema_valid"]) for r in rows), n),
        "checks_pass_rate": _rate(sum(bool(r["checks_pass"]) for r in rows), n),
        "parseable_rate": _rate(len(parseable), n),
        "outcomes": {k: sum(r.get("outcome") == k for r in rows) for k in OUTCOMES},
        "fenced": sum(bool(r.get("fenced")) for r in rows),
        "truncated": sum(bool(r.get("truncated")) for r in rows),
        "over_citation_cap": sum(bool(r.get("over_citation_cap")) for r in parseable),
        "cited_every_supplied_id": sum(bool(r.get("cited_every_supplied")) for r in parseable),
        "unsupplied_id_row_rate": _rate(
            sum(r.get("unsupplied_ids", 0) > 0 for r in parseable), len(parseable)
        ),
        "real_id_share": _rate(supplied_cited, cited),
        "unsupplied_ids": unsupplied,
        "unsupplied_ids_suffix_dropped": sum(
            r.get("unsupplied_suffix_dropped", 0) for r in parseable
        ),
        "legacy_fabricated_id_rate": _rate(sum(bool(r.get("legacy_fabricated")) for r in rows), n),
        "abstain_rate": _rate(sum(bool(r.get("abstain")) for r in parseable), len(parseable)),
        "abstained_with_evidence": sum(
            bool(r.get("abstain")) and r.get("evidence_supplied", 0) > 0 for r in parseable
        ),
        "no_evidence_requests_abstained": f"{sum(bool(r.get('abstain')) for r in no_evidence)}"
        f"/{len(no_evidence)}",
        "score_distribution": {
            f"{k:g}": v for k, v in sorted(Counter(float(r["score"]) for r in scored).items())
        },
        "score_mean": round(statistics.mean(r["score"] for r in scored), 3) if scored else None,
        "score_stdev": round(statistics.pstdev(r["score"] for r in scored), 3)
        if len(scored) > 1
        else None,
        "confidence_mean": round(statistics.mean(confident), 3) if confident else None,
        "confidence_at_least_0_8_share": _rate(sum(c >= 0.8 for c in confident), len(confident)),
        "named_blocker": sum(bool(r.get("named_blocker")) for r in parseable),
        "named_duplicate": sum(bool(r.get("named_duplicate")) for r in parseable),
        "latency_p50_s": _nearest_rank(seconds, 0.50),
        "latency_p95_s": _nearest_rank(seconds, 0.95),
        "gpu_seconds_per_request": round(sum(seconds) / n, 3) if seconds and n else None,
        "tokens_in_mean": round(statistics.mean(r["tokens_in"] for r in rows), 1)
        if rows and all("tokens_in" in r for r in rows)
        else None,
        "tokens_out_per_s": round(sum(r["tokens_out"] for r in rows) / sum(seconds), 3)
        if seconds and sum(seconds)
        else None,
        "peak_gpu_gib": max(gpu_peaks) if gpu_peaks else None,
        "peak_cpu_rss_gib": max(cpu_peaks) if cpu_peaks else None,
        "rows_with_human_target": len(targeted),
        "abstain_agreement_with_human": _rate(abstain_match, len(targeted)),
        "labelled_rows": len(labelled),
        "mae": round(statistics.mean(errors), 3) if errors else None,
        "within_1": _rate(sum(e <= 1 for e in errors), len(errors)),
        # Additive in benchmark/2: each human-reference metric with its denominator.
        "human_reference": human_reference(rows),
        "latency_rows": len(seconds),
        "grounding_denominators": {
            "cited_ids": cited,
            "parseable_rows": len(parseable),
            "all_requests": n,
        },
    }


def by_dimension(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    table: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        table[str(row["dimension"])][str(row.get("outcome"))] += 1
    return {dim: dict(sorted(c.items())) for dim, c in sorted(table.items())}


def load_bundle_rows(path: Path) -> list[dict[str, Any]]:
    """Request rows from a bundle zip or from a directory where it was extracted."""
    if path.is_dir():
        found = sorted(path.rglob("data/requests.jsonl"))
        if not found:
            raise FileNotFoundError(f"no data/requests.jsonl under {path}")
        text = found[0].read_text(encoding="utf-8")
    else:
        with zipfile.ZipFile(path) as archive:
            text = archive.read("data/requests.jsonl").decode("utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def reassess(
    raw: Sequence[Mapping[str, Any]], bundle: Sequence[Mapping[str, Any]], max_new_tokens: int
) -> list[dict[str, Any]]:
    """Join raw outputs to their requests and assess them with the current checks.

    Rows carrying ``request_key`` are matched by key. Older rows (batch 5A) are matched by
    position within each candidate, and their probe and dimension must agree.
    """
    requests = [ModelScoreRequest.model_validate(b["request"]) for b in bundle]
    keyed = {request_key(r): (b, r) for b, r in zip(bundle, requests, strict=True)}
    position: Counter[str] = Counter()
    out: list[dict[str, Any]] = []
    for row in raw:
        candidate = str(row["candidate"])
        if "request_key" in row:
            source, request = keyed[str(row["request_key"])]
        else:
            source, request = bundle[position[candidate]], requests[position[candidate]]
            position[candidate] += 1
            if source["probe"] != row["probe"] or request.dimension.value != row["dimension"]:
                raise ValueError(f"raw row does not line up with the bundle: {row['probe']}")
        assessed = assess(
            request,
            str(row["text"]),
            int(row["tokens_out"]),
            max_new_tokens,
            str(row.get("prompt_version", "m10-prompt@v2")),
        )
        kept = {k: row[k] for k in ("seconds", "tokens_in", "tokens_out") if k in row}
        if row.get("prompt_version"):
            kept["prompt_version"] = str(row["prompt_version"])
        for k in ("peak_gib", "peak_gpu_gib", "peak_rss_gib"):
            if row.get(k) is not None:
                kept[k] = row[k]
        out.append(
            {"candidate": candidate, "dimension": request.dimension.value, "agent": request.agent}
            | kept
            | assessed
            | {"target": source.get("target")}
            | ({"request_key": str(row["request_key"])} if "request_key" in row else {})
        )
    return out


def report(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    candidates = list(dict.fromkeys(str(r["candidate"]) for r in rows))
    return {
        "schema": SCHEMA,
        "summary": {c: summarise([r for r in rows if r["candidate"] == c]) for c in candidates},
        "outcomes_by_dimension": {
            c: by_dimension(r for r in rows if r["candidate"] == c) for c in candidates
        },
        "outcomes_by_evidence_count": {
            c: by_evidence(r for r in rows if r["candidate"] == c) for c in candidates
        },
    }


def by_evidence(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    table: dict[int, Counter[str]] = defaultdict(Counter)
    for row in rows:
        table[int(row["evidence_supplied"])][str(row.get("outcome"))] += 1
    return {str(k): dict(sorted(v.items())) for k, v in sorted(table.items())}


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--max-new-tokens", type=int, default=400)
    parser.add_argument("--source", default="", help="results file name, recorded in the report")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    lines = args.raw.read_text(encoding="utf-8").splitlines()
    raw = [json.loads(line) for line in lines if line.strip()]
    rows = reassess(raw, load_bundle_rows(args.bundle), args.max_new_tokens)
    result = {"source": args.source or args.raw.name, "max_new_tokens": args.max_new_tokens}
    text = json.dumps(result | report(rows), indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
