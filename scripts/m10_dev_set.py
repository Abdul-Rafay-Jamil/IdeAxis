"""Blind human labels for the M10 model-selection development set (not the golden verdict set).

Each developer labels the exact M10 requests in a dev bundle without seeing any model output:

    python -m scripts.m10_kaggle_bundle --ideas eval/m10/dev-ideas.json \
        --name ideaxis-m10-dev-bundle --out E:/ideaxis-artifacts/m10/dev
    python -m scripts.m10_dev_set sheet E:/.../ideaxis-m10-dev-bundle.zip \
        --out E:/.../dev-<handle>.csv
    python -m scripts.m10_dev_set apply E:/.../ideaxis-m10-dev-bundle.zip \
        E:/.../dev-momin.csv E:/.../dev-rafay.csv [--reconciled E:/.../dev-reconciled.csv] \
        --out eval/m10/dev-labels.json

Sheets hold third-party evidence excerpts, so they are written OUTSIDE Git. The labels file
holds request keys, scores, ids, handles and short reasons only, so it may be committed; keep
reasons free of quotes from the evidence.

Target policy (documented in docs/architecture/model-selection.md): two labels that agree on
abstention and lie within 0.5 give ``agreed`` and the mean score; one label gives ``single``;
otherwise the row is ``needs_reconciliation`` and has no target until a reconciliation row,
signed by both handles joined with ``+``, is applied.
"""

import argparse
import csv
import json
import statistics
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from scripts.m10_benchmark_report import load_bundle_rows
from scripts.m10t_dataset import outside_repo
from shared.schemas.inference import Extra, ModelScoreRequest

SCHEMA = "ideaxis.m10.dev-labels/1"
CONTEXT_COLUMNS = [
    "request_key", "idea_id", "agent", "dimension", "idea_text", "profile", "features",
    "rubric", "evidence", "gate_fields_asked",
]  # fmt: skip
REVIEWER_COLUMNS = [
    "reviewer", "expected_abstain", "expected_score", "expected_confidence",
    "relevant_evidence_ids", "expected_build_hours", "expected_blocker",
    "expected_duplicate_evidence_id", "evidence_situation", "reason",
]  # fmt: skip
SITUATIONS = {"strong", "weak", "conflicting", "insufficient", "none"}
_YES, _NO = {"yes", "y", "true"}, {"no", "n", "false"}


def sheet_rows(bundle: Sequence[dict[str, Any]]) -> list[dict[str, str]]:
    """One row per request with everything a reviewer needs. Reviewer columns stay blank."""
    rows = []
    for item in bundle:
        r = ModelScoreRequest.model_validate(item["request"])
        p = r.profile
        rows.append(
            {
                "request_key": str(item["request_key"]),
                "idea_id": str(item["probe"]),
                "agent": r.agent,
                "dimension": r.dimension.value,
                "idea_text": r.idea_text,
                "profile": (
                    f"skills={', '.join(p.skills)}; {p.hours_per_week:g} h/week x "
                    f"{p.weeks_available} weeks; team {p.team_size}; {p.compute.value}; "
                    f"goal {p.goal.value}"
                ),
                "features": "; ".join(f"{k}={v:g}" for k, v in sorted(r.features.items())),
                "rubric": f"{r.rubric.question} | "
                + " | ".join(f"{k}: {v}" for k, v in sorted(r.rubric.anchors.items())),
                "evidence": "\n".join(
                    f"[{e.evidence_id}] ({e.source}) {e.quote}" for e in r.evidence
                )
                or "(no evidence supplied)",
                "gate_fields_asked": " ".join(x.value for x in r.extras),
            }
            | dict.fromkeys(REVIEWER_COLUMNS, "")
        )
    return rows


def _flag(value: str, field: str) -> bool:
    folded = value.strip().casefold()
    if folded in _YES:
        return True
    if folded in _NO:
        return False
    raise ValueError(f"{field} must be yes or no, not {value!r}")


def _float(value: str) -> float | None:
    return float(value) if value.strip() else None


def parse_label(row: dict[str, str], request: ModelScoreRequest) -> dict[str, Any]:
    """Validate one filled reviewer row against the request it labels."""
    abstain = _flag(row["expected_abstain"], "expected_abstain")
    score = _float(row["expected_score"])
    confidence = _float(row.get("expected_confidence", ""))
    if abstain and score is not None:
        raise ValueError("an abstaining label has no score")
    if not abstain and (score is None or not 0 <= score <= 5 or (score * 2) % 1):
        raise ValueError("expected_score must be 0 to 5 in steps of 0.5")
    if confidence is not None and not 0 <= confidence <= 1:
        raise ValueError("expected_confidence must be between 0 and 1")
    supplied = {e.evidence_id for e in request.evidence}
    ids = row.get("relevant_evidence_ids", "").split()
    if unknown := [i for i in ids if i not in supplied]:
        raise ValueError(f"relevant_evidence_ids were not supplied: {', '.join(unknown)}")
    situation = row.get("evidence_situation", "").strip().casefold() or "none"
    if situation not in SITUATIONS:
        raise ValueError(f"evidence_situation must be one of {sorted(SITUATIONS)}")
    label: dict[str, Any] = {
        "reviewer": row["reviewer"].strip(),
        "abstain": abstain,
        "score": score,
        "confidence": confidence,
        "evidence_ids": ids,
        "evidence_situation": situation,
        "reason": row.get("reason", "").strip()[:600],
    }
    if Extra.BUILD_HOURS in request.extras:
        label["estimated_build_hours"] = _float(row.get("expected_build_hours", ""))
    if Extra.BLOCKER in request.extras:
        label["legal_or_safety_blocker"] = row.get("expected_blocker", "").strip() or None
    if Extra.DUPLICATE in request.extras:
        dup = row.get("expected_duplicate_evidence_id", "").strip() or None
        if dup is not None and dup not in supplied:
            raise ValueError("expected_duplicate_evidence_id was not supplied")
        label["duplicate_evidence_id"] = dup
    return label


def _target(labels: list[dict[str, Any]], status: str) -> dict[str, Any]:
    scores = [x["score"] for x in labels if x["score"] is not None]
    return {
        "abstain": labels[0]["abstain"],
        "score": round(statistics.mean(scores), 2) if scores else None,
        "status": status,
        "reviewers": [x["reviewer"] for x in labels],
    }


def combine(
    bundle: Sequence[dict[str, Any]],
    sheets: Iterable[Iterable[dict[str, str]]],
    reconciled: Iterable[dict[str, str]] = (),
) -> tuple[dict[str, Any], list[str]]:
    """Merge filled sheets into the labels file. Returns it and the row errors found."""
    requests = {
        str(b["request_key"]): (b, ModelScoreRequest.model_validate(b["request"])) for b in bundle
    }
    by_key: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    for sheet in sheets:
        for row in sheet:
            if not row.get("reviewer", "").strip():
                continue  # not labelled yet
            key = row.get("request_key", "")
            if key not in requests:
                errors.append(f"{key}: not in this bundle (evidence changed?)")
                continue
            try:
                label = parse_label(row, requests[key][1])
            except ValueError as exc:
                errors.append(f"{key} ({row['reviewer']}): {exc}")
                continue
            existing = by_key.setdefault(key, [])
            if any(x["reviewer"] == label["reviewer"] for x in existing):
                errors.append(f"{key}: {label['reviewer']} labelled it twice")
                continue
            existing.append(label)
    final: dict[str, dict[str, Any]] = {}
    for row in reconciled:
        key, reviewer = row.get("request_key", ""), row.get("reviewer", "").strip()
        if key in requests and reviewer:
            if "+" not in reviewer:
                errors.append(f"{key}: a reconciliation is signed by both handles, a+b")
                continue
            try:
                final[key] = parse_label(row, requests[key][1])
            except ValueError as exc:
                errors.append(f"{key} (reconciliation): {exc}")
    rows = []
    for key, (item, request) in requests.items():
        labels = by_key.get(key, [])
        target: dict[str, Any] | None
        if key in final:
            status, target = "reconciled", _target([final[key]], "reconciled")
        elif len(labels) == 1:
            status, target = "single", _target(labels, "single")
        elif len(labels) >= 2:
            a, b = labels[0], labels[1]
            close = a["abstain"] == b["abstain"] and (
                a["abstain"] or abs(a["score"] - b["score"]) <= 0.5
            )
            status = "agreed" if close else "needs_reconciliation"
            target = _target(labels[:2], "agreed") if close else None
        else:
            status, target = "unlabelled", None
        rows.append(
            {
                "request_key": key,
                "idea_id": item["probe"],
                "dimension": request.dimension.value,
                "labels": labels,
                "reconciliation": final.get(key),
                "status": status,
                "target": target,
            }
        )
    return {"schema": SCHEMA, "rows": rows, "agreement": agreement(rows)}, errors


def agreement(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Inter-reviewer agreement on rows that two people labelled independently."""
    pairs = [r["labels"][:2] for r in rows if len(r["labels"]) >= 2]
    scored = [(a["score"], b["score"]) for a, b in pairs if not a["abstain"] and not b["abstain"]]
    gaps = [abs(x - y) for x, y in scored]
    return {
        "double_labelled": len(pairs),
        "abstain_agreement": round(
            sum(a["abstain"] == b["abstain"] for a, b in pairs) / len(pairs), 3
        )
        if pairs
        else None,
        "score_mae_between_reviewers": round(statistics.mean(gaps), 3) if gaps else None,
        "score_within_1": round(sum(g <= 1 for g in gaps) / len(gaps), 3) if gaps else None,
        "status": dict(Counter(r["status"] for r in rows)),
    }


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("sheet")
    p.add_argument("bundle", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("apply")
    p.add_argument("bundle", type=Path)
    p.add_argument("sheets", type=Path, nargs="+")
    p.add_argument("--reconciled", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    bundle = load_bundle_rows(args.bundle)
    if any("request_key" not in b for b in bundle):
        raise SystemExit("Rebuild the bundle: rows need request_key (scripts.m10_kaggle_bundle).")
    if args.command == "sheet":
        out = outside_repo(args.out)
        with out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CONTEXT_COLUMNS + REVIEWER_COLUMNS)
            writer.writeheader()
            writer.writerows(sheet_rows(bundle))
        print(f"{len(bundle)} requests to label -> {out}")
        return
    labels, errors = combine(
        bundle,
        [_read(s) for s in args.sheets],
        _read(args.reconciled) if args.reconciled else [],
    )
    for error in errors:
        print("error:", error)
    if errors:
        raise SystemExit(f"{len(errors)} row(s) need fixing; nothing written.")
    args.out.write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(labels["agreement"], indent=2))


if __name__ == "__main__":
    main()
