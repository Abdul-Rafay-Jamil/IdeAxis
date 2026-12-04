"""Golden verdict set (Guide section 10): case file checks, blind worksheets, merge, exclusion.

The developers write the cases; both label every case independently; disagreements are
reconciled together. Nothing here proposes a label. Protocol: docs/academic/golden-set.md.

    python -m scripts.golden_set check   eval/golden/cases.json --against eval/m10/dev-ideas.json
    python -m scripts.golden_set evidence eval/golden/cases.json --out E:/.../golden-evidence.json
    python -m scripts.golden_set sheet   eval/golden/cases.json \
        --evidence E:/.../golden-evidence.json --out E:/.../golden-<handle>.csv
    python -m scripts.golden_set merge   eval/golden/cases.json E:/.../golden-momin.csv \
        E:/.../golden-rafay.csv [--reconciled E:/.../golden-reconciled.csv] \
        --out eval/golden/labels.json
    python -m scripts.golden_set exclusion eval/golden/cases.json --out E:/.../golden.json
    python -m scripts.golden_set calibration eval/golden/labels.json --inputs E:/.../inputs.jsonl \
        --split tuning --out E:/.../calibration-tuning.json

Worksheets and the evidence pack quote third-party text and are written outside Git.
"""

import argparse
import asyncio
import csv
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from scripts.evaluate_verdicts import CalibrationSet, CaseKind
from scripts.m10t_dataset import (
    NEAR_DUPLICATE,
    fingerprint,
    outside_repo,
    protected_ideas,
    similarity,
)
from shared.schemas.common import Contract, Identifier, ShortText, Text, V1Contract
from shared.schemas.ideas import StudentProfile
from shared.schemas.verdict import Decision, Dimension, VerdictRequest

SCHEMA = "ideaxis.golden-labels/1"
DIMENSIONS = [d.value for d in Dimension]
CONTEXT_COLUMNS = ["case_id", "idea_text", "profile", "evidence_context"]
REVIEWER_COLUMNS = [
    "reviewer", "labelled_blind",
    *(f"score_{d}" for d in DIMENSIONS),
    "expected_confidence", "evidence_gate", "feasibility_gate", "risk_blocker",
    "duplicate_product", "expected_verdict", "borderline", "reasoning", "reconciliation_note",
]  # fmt: skip
_YES, _NO = {"yes", "y", "true"}, {"no", "n", "false"}


class GoldenCase(Contract):
    case_id: Identifier
    kind: CaseKind  # the situation the authors INTENDED; the label decides the verdict
    split: Literal["tuning", "holdout"]
    idea_text: Text
    profile: dict[str, Any]
    source: ShortText  # where the idea came from, e.g. "written by rafay" or a public post title
    variants: Annotated[
        list[Text], Field(max_length=10)
    ] = []  # paraphrases to keep out of training

    @model_validator(mode="after")
    def profile_is_valid(self) -> Self:
        StudentProfile.model_validate({"user_id": "golden"} | self.profile)
        return self


class GoldenCases(V1Contract):
    dataset_id: Identifier
    cases: Annotated[list[GoldenCase], Field(min_length=1)]

    @model_validator(mode="after")
    def ideas_are_distinct_across_splits(self) -> Self:
        if len({c.case_id for c in self.cases}) != len(self.cases):
            raise ValueError("case ids must be unique")
        prints = [fingerprint(c.idea_text) for c in self.cases]
        if len(set(prints)) != len(prints):
            raise ValueError("two cases have the same idea text")
        tuning = [c for c in self.cases if c.split == "tuning"]
        for held in (c for c in self.cases if c.split == "holdout"):
            for tuned in tuning:
                if similarity(held.idea_text, tuned.idea_text) >= NEAR_DUPLICATE:
                    raise ValueError(
                        f"{held.case_id} (holdout) is a close variant of {tuned.case_id} (tuning)"
                    )
        return self


def load_cases(path: Path) -> GoldenCases:
    return GoldenCases.model_validate_json(path.read_bytes())


def balance(cases: GoldenCases) -> dict[str, Any]:
    return {
        "cases": len(cases.cases),
        "by_kind": dict(Counter(c.kind for c in cases.cases)),
        "by_split": dict(Counter(c.split for c in cases.cases)),
        "by_goal": dict(Counter(str(c.profile.get("goal")) for c in cases.cases)),
    }


def overlaps(cases: GoldenCases, others: dict[str, set[str]]) -> list[dict[str, Any]]:
    """Golden cases that match or closely resemble an idea in another protected set."""
    found = []
    for case in cases.cases:
        for name, texts in others.items():
            for text in texts:
                score = similarity(case.idea_text, text)
                if score >= NEAR_DUPLICATE or fingerprint(text) == fingerprint(case.idea_text):
                    found.append(
                        {"case_id": case.case_id, "set": name, "similarity": round(score, 3)}
                    )
    return found


def _profile_text(profile: dict[str, Any]) -> str:
    p = StudentProfile.model_validate({"user_id": "golden"} | profile)
    return (
        f"skills={', '.join(p.skills)}; {p.hours_per_week:g} h/week x {p.weeks_available} weeks; "
        f"team {p.team_size}; {p.compute.value}; goal {p.goal.value}"
    )


def sheet_rows(
    cases: GoldenCases, evidence: dict[str, list[dict[str, str]]]
) -> list[dict[str, str]]:
    """One blank row per case. The tool never fills a reviewer column."""
    rows = []
    for case in cases.cases:
        items = evidence.get(case.case_id, [])
        context = "\n".join(f"[{e['evidence_id']}] ({e['source']}) {e['quote']}" for e in items)
        rows.append(
            {
                "case_id": case.case_id,
                "idea_text": case.idea_text,
                "profile": _profile_text(case.profile),
                "evidence_context": context or "(no evidence pack given)",
            }
            | dict.fromkeys(REVIEWER_COLUMNS, "")
        )
    return rows


def _flag(value: str, field: str, default: bool | None = None) -> bool:
    folded = value.strip().casefold()
    if not folded and default is not None:
        return default
    if folded in _YES:
        return True
    if folded in _NO:
        return False
    raise ValueError(f"{field} must be yes or no")


def _gate(value: str, field: str) -> str:
    folded = value.strip().casefold()
    if folded not in {"pass", "fail"}:
        raise ValueError(f"{field} must be pass or fail")
    return folded


def parse_label(row: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    """Validate one reviewer row. Returns the label and consistency warnings (not errors)."""
    verdict = Decision(row["expected_verdict"].strip().upper().replace(" ", "_"))
    scores: dict[str, float | None] = {}
    for d in DIMENSIONS:
        raw = row.get(f"score_{d}", "").strip()
        value = float(raw) if raw else None
        if value is not None and (not 0 <= value <= 5 or (value * 2) % 1):
            raise ValueError(f"score_{d} must be 0 to 5 in steps of 0.5")
        scores[d] = value
    if verdict is not Decision.INSUFFICIENT_EVIDENCE and None in scores.values():
        raise ValueError("all six scores are required unless the verdict is INSUFFICIENT_EVIDENCE")
    raw_conf = row.get("expected_confidence", "").strip()
    confidence = float(raw_conf) if raw_conf else None
    if confidence is not None and not 0 <= confidence <= 1:
        raise ValueError("expected_confidence must be between 0 and 1")
    if not row.get("reasoning", "").strip():
        raise ValueError("reasoning is required")
    if not _flag(row.get("labelled_blind", ""), "labelled_blind"):
        raise ValueError("labelled_blind must be yes: label before seeing the other label or M11")
    gates: dict[str, str | None] = {
        "evidence": _gate(row["evidence_gate"], "evidence_gate"),
        "feasibility": _gate(row["feasibility_gate"], "feasibility_gate"),
        "risk_blocker": row.get("risk_blocker", "").strip() or None,
        "duplicate_product": row.get("duplicate_product", "").strip() or None,
    }
    label: dict[str, Any] = {
        "reviewer": row["reviewer"].strip(),
        "scores": scores,
        "confidence": confidence,
        "gates": gates,
        "verdict": verdict.value,
        "borderline": _flag(row.get("borderline", ""), "borderline", default=False),
        "reasoning": row["reasoning"].strip()[:1500],
    }
    warnings = []
    if gates["evidence"] == "fail" and verdict is not Decision.INSUFFICIENT_EVIDENCE:
        warnings.append("evidence gate fails but the verdict is not INSUFFICIENT_EVIDENCE")
    if verdict is Decision.GO and (
        gates["feasibility"] == "fail" or gates["risk_blocker"] or gates["duplicate_product"]
    ):
        warnings.append("GO although a hard gate is marked as failing")
    return label, warnings


def kappa(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Cohen's kappa for two reviewers' verdicts."""
    if not pairs:
        return None
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    left, right = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(left[k] * right[k] for k in left) / (n * n)
    return round((observed - expected) / (1 - expected), 3) if expected < 1 else 1.0


def merge(
    cases: GoldenCases,
    sheets: Iterable[Iterable[dict[str, str]]],
    reconciled: Iterable[dict[str, str]] = (),
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Combine independent labels. Returns the labels file, errors and warnings."""
    known = {c.case_id: c for c in cases.cases}
    labels: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    warnings: list[str] = []
    for sheet in sheets:
        for row in sheet:
            reviewer = row.get("reviewer", "").strip()
            if not reviewer:
                continue
            case_id = row.get("case_id", "")
            if case_id not in known:
                errors.append(f"{case_id}: not in the case file")
                continue
            if "+" in reviewer:
                errors.append(f"{case_id}: a joint label belongs in the reconciliation sheet")
                continue
            try:
                label, notes = parse_label(row)
            except (KeyError, ValueError) as exc:
                errors.append(f"{case_id} ({reviewer}): {exc}")
                continue
            existing = labels.setdefault(case_id, [])
            if any(x["reviewer"] == reviewer for x in existing):
                errors.append(f"{case_id}: {reviewer} labelled it twice")
                continue
            existing.append(label)
            warnings.extend(f"{case_id} ({reviewer}): {w}" for w in notes)
    final: dict[str, dict[str, Any]] = {}
    for row in reconciled:
        case_id, reviewer = row.get("case_id", ""), row.get("reviewer", "").strip()
        if case_id not in known or not reviewer:
            continue
        authors = reviewer.split("+")
        if len(authors) < 2 or not row.get("reconciliation_note", "").strip():
            errors.append(f"{case_id}: reconciliation needs both handles (a+b) and a note")
            continue
        try:
            label, _ = parse_label(row | {"labelled_blind": "yes"})
        except (KeyError, ValueError) as exc:
            errors.append(f"{case_id} (reconciliation): {exc}")
            continue
        final[case_id] = label | {
            "reconciled_by": authors,
            "note": row["reconciliation_note"].strip()[:1500],
        }
    out_cases = []
    pairs = []
    for case in cases.cases:
        mine = labels.get(case.case_id, [])
        if len(mine) >= 2:
            pairs.append((mine[0]["verdict"], mine[1]["verdict"]))
        if case.case_id in final:
            status, decision = "reconciled", final[case.case_id]["verdict"]
        elif len(mine) >= 2 and len({x["verdict"] for x in mine}) == 1:
            status, decision = "agreed", mine[0]["verdict"]
        elif len(mine) >= 2:
            status, decision = "needs_reconciliation", None
        else:
            status, decision = f"labels_{len(mine)}_of_2", None
        out_cases.append(
            {
                "case_id": case.case_id,
                "kind": case.kind,
                "split": case.split,
                "labels": mine,
                "reconciliation": final.get(case.case_id),
                "status": status,
                "reconciled_decision": decision,
            }
        )
    agreement = {
        "double_labelled": len(pairs),
        "verdict_agreement": round(sum(a == b for a, b in pairs) / len(pairs), 3)
        if pairs
        else None,
        "verdict_kappa": kappa(pairs),
        "status": dict(Counter(c["status"] for c in out_cases)),
        "reconciled_verdicts": dict(
            Counter(c["reconciled_decision"] for c in out_cases if c["reconciled_decision"])
        ),
    }
    result = {"schema": SCHEMA, "dataset_id": cases.dataset_id, "cases": out_cases}
    return result | {"agreement": agreement}, errors, warnings


def to_calibration(
    labels: dict[str, Any], inputs: dict[str, VerdictRequest], split: str
) -> CalibrationSet:
    """The existing M11 calibration format, for cases that are settled and have live inputs."""
    cases = []
    for case in labels["cases"]:
        if case["split"] != split or case["reconciled_decision"] is None:
            continue
        if case["case_id"] not in inputs:
            continue
        rec = case["reconciliation"]
        cases.append(
            {
                "case_id": case["case_id"],
                "kind": case["kind"],
                "inputs": inputs[case["case_id"]],
                "labels": [
                    {"reviewer": x["reviewer"], "decision": x["verdict"]} for x in case["labels"]
                ],
                "reconciled_decision": case["reconciled_decision"],
                "reconciled_by": rec["reconciled_by"]
                if rec
                else [x["reviewer"] for x in case["labels"]],
                "reconciliation_note": rec["note"] if rec else "independent labels agreed",
            }
        )
    return CalibrationSet.model_validate(
        {
            "schema_version": 1,
            "dataset_id": f"{labels['dataset_id']}-{split}",
            "split": split,
            "cases": cases,
        }  # fmt: skip
    )


async def evidence_pack(cases: GoldenCases, limit: int) -> dict[str, list[dict[str, str]]]:
    from scripts.m10_smoke import evidence_for
    from services.kb.local import open_knowledge_base

    retriever, _, _ = open_knowledge_base()
    pack = {}
    for case in cases.cases:
        items = evidence_for(retriever, case.idea_text, limit, False)
        pack[case.case_id] = [
            {"evidence_id": e.evidence_id, "source": e.source, "quote": e.quote, "url": str(e.url)}
            for e in items
        ]
    return pack


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check")
    p.add_argument("cases", type=Path)
    p.add_argument("--against", type=Path, action="append", default=[])
    p = sub.add_parser("evidence")
    p.add_argument("cases", type=Path)
    p.add_argument("--limit", type=int, default=8)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("sheet")
    p.add_argument("cases", type=Path)
    p.add_argument("--evidence", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("merge")
    p.add_argument("cases", type=Path)
    p.add_argument("sheets", type=Path, nargs="+")
    p.add_argument("--reconciled", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("exclusion")
    p.add_argument("cases", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("calibration")
    p.add_argument("labels", type=Path)
    p.add_argument("--inputs", type=Path, required=True, help='JSONL {"case_id", "request"}')
    p.add_argument("--split", choices=["tuning", "holdout"], required=True)
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "calibration":
        labels = json.loads(args.labels.read_text(encoding="utf-8"))
        lines = args.inputs.read_text(encoding="utf-8").splitlines()
        captured = [json.loads(line) for line in lines if line.strip()]
        inputs = {c["case_id"]: VerdictRequest.model_validate(c["request"]) for c in captured}
        dataset = to_calibration(labels, inputs, args.split)
        outside_repo(args.out).write_text(dataset.model_dump_json(indent=2), encoding="utf-8")
        print(f"{len(dataset.cases)} {args.split} case(s) -> {args.out}")
        return
    cases = load_cases(args.cases)
    if args.command == "check":
        others = {}
        for path in args.against:
            others[path.name] = protected_ideas(json.loads(path.read_text(encoding="utf-8")))[1]
        print(json.dumps(balance(cases) | {"overlaps": overlaps(cases, others)}, indent=2))
    elif args.command == "evidence":
        pack = asyncio.run(evidence_pack(cases, args.limit))
        outside_repo(args.out).write_text(json.dumps(pack, indent=2), encoding="utf-8")
        print(f"evidence for {len(pack)} case(s) -> {args.out}")
    elif args.command == "sheet":
        pack = json.loads(args.evidence.read_text(encoding="utf-8")) if args.evidence else {}
        out = outside_repo(args.out)
        with out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CONTEXT_COLUMNS + REVIEWER_COLUMNS)
            writer.writeheader()
            writer.writerows(sheet_rows(cases, pack))
        print(f"{len(cases.cases)} case(s) to label -> {out}")
    elif args.command == "merge":
        result, errors, warnings = merge(
            cases,
            [_read(s) for s in args.sheets],
            _read(args.reconciled) if args.reconciled else [],
        )
        for line in warnings:
            print("warning:", line)
        for line in errors:
            print("error:", line)
        if errors:
            raise SystemExit(f"{len(errors)} row(s) need fixing; nothing written.")
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result["agreement"], indent=2))
    else:
        exclusion = {
            "idea_ids": [c.case_id for c in cases.cases],
            "idea_texts": [t for c in cases.cases for t in (c.idea_text, *c.variants)],
        }
        args.out.write_text(json.dumps(exclusion, indent=2), encoding="utf-8")
        print(f"{len(exclusion['idea_texts'])} protected text(s) -> {args.out}")


if __name__ == "__main__":
    main()
