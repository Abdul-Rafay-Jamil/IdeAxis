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
import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import Field, ValidationError, model_validator

from scripts.evaluate_verdicts import CalibrationSet, CaseKind
from scripts.m10t_dataset import (
    NEAR_DUPLICATE,
    fingerprint,
    outside_repo,
    protected_ideas,
    similarity,
)
from services.verdict.engine import GO_FLOOR_DIMENSIONS, MAX_SCORE
from services.verdict.rules import DEFAULT_WEIGHTS
from shared.schemas.common import Contract, Identifier, ShortText, Text, V1Contract
from shared.schemas.ideas import Goal, StudentProfile
from shared.schemas.verdict import Decision, Dimension, Thresholds, VerdictRequest

SCHEMA = "ideaxis.golden-labels/1"
DIMENSIONS = [d.value for d in Dimension]
CONTEXT_COLUMNS = ["case_id", "idea_text", "profile", "evidence_context"]
# Guide section 10 asks for "a human verdict for each" case and a note of who labelled what.
# Those four columns are the COMPULSORY judgment. Everything prefixed opt_ is our optional
# extra: it explains a disagreement or a wrong M11 verdict, but no requirement asks for it.
REQUIRED_COLUMNS = ["reviewer", "labelled_blind", "expected_verdict", "reasoning"]
OPTIONAL_COLUMNS = [
    *(f"opt_score_{d}" for d in DIMENSIONS),
    "opt_confidence", "opt_evidence_gate", "opt_feasibility_gate", "opt_risk_blocker",
    "opt_duplicate_product", "opt_borderline",
]  # fmt: skip
# Filled only in the reconciliation sheet, signed by both handles joined with "+".
REVIEWER_COLUMNS = [*REQUIRED_COLUMNS, *OPTIONAL_COLUMNS, "reconciliation_note"]
SLOT_COLUMNS = [
    "case_id", "split", "kind", "intended_verdict", "must_exercise", "author",
    "idea_text", "skills", "hours_per_week", "weeks_available", "team_size", "compute", "goal",
    "interests", "source", "variants",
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


# The coverage plan for ONE split (12 cases). The golden set is two such splits, tuning and
# holdout: 24 cases, 6 per verdict class except NO-GO (8) and INSUFFICIENT (4). It covers each
# of the four hard gates once per split and two borderline cases per split. "intended_verdict"
# is the authors' design intent for coverage, never a label: the independent human labels
# decide, and the labellers never see it.
SPLIT_PLAN: list[tuple[str, str, str]] = [
    ("clear_go", "GO",
     "strong evidence (3+ sources, 2+ platforms) and a build that fits the hours with margin"),
    ("borderline", "GO",
     "weighted score near T_go 70, or GO that flips to PIVOT under the sensitivity check"),
    ("clear_go", "GO",
     "a different goal and team size than the other GO cases (course project or team of 3-4)"),
    ("clear_pivot", "PIVOT", "one clearly weakest dimension that the card can name; gates pass"),
    ("clear_pivot", "PIVOT",
     "one dimension below the 1.5 floor although the weighted score is above T_no"),
    ("borderline", "PIVOT", "weighted score near T_no 50, where PIVOT or NO-GO can be argued"),
    ("clear_no_go", "NO-GO",
     "FEASIBILITY gate: the build needs more hours than the student has"),
    ("clear_no_go", "NO-GO", "RISK gate: a named legal, privacy or safety blocker"),
    ("clear_no_go", "NO-GO",
     "DUPLICATE gate: an existing product with the same core features for the same users"),
    ("clear_no_go", "NO-GO", "score below T_no 50 with every hard gate passing"),
    ("thin_evidence", "INSUFFICIENT_EVIDENCE",
     "EVIDENCE gate: fewer than 3 independent sources or fewer than 2 platforms"),
    ("thin_evidence", "INSUFFICIENT_EVIDENCE", "gates pass but overall confidence is below 0.5"),
]  # fmt: skip


def plan_rows() -> list[dict[str, str]]:
    """The blank slot sheet: one row per planned case. Authors fill the right-hand columns."""
    rows = []
    for s, split in enumerate(("tuning", "holdout")):
        for i, (kind, verdict, exercise) in enumerate(SPLIT_PLAN):
            planned = {
                "case_id": f"g{s * len(SPLIT_PLAN) + i + 1:02d}", "split": split, "kind": kind,
                "intended_verdict": verdict, "must_exercise": exercise,
                "author": ("momin", "rafay")[i % 2],
            }  # fmt: skip
            rows.append(planned | dict.fromkeys(SLOT_COLUMNS[len(planned) :], ""))
    return rows


def _list(value: str, sep: str) -> list[str]:
    return [part.strip() for part in value.split(sep) if part.strip()]


def cases_from_slots(
    rows: Iterable[dict[str, str]], dataset_id: str = "golden-v1"
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Validate filled slot rows into a case file. Returns it, errors and unfilled case ids.

    A row counts as filled when ``idea_text`` is not blank. Lists use ``;`` (skills,
    interests) and ``|`` (variants). ``source`` is required: say who wrote the idea, and if an
    AI assistant drafted it, say that.
    """
    cases: list[dict[str, Any]] = []
    errors: list[str] = []
    unfilled: list[str] = []
    for row in rows:
        case_id = row.get("case_id", "").strip()
        if not row.get("idea_text", "").strip():
            unfilled.append(case_id)
            continue
        try:
            case = {
                "case_id": case_id, "kind": row["kind"].strip(), "split": row["split"].strip(),
                "idea_text": row["idea_text"].strip(), "source": row.get("source", "").strip(),
                "variants": _list(row.get("variants", ""), "|"),
                "profile": {
                    "skills": _list(row.get("skills", ""), ";"),
                    "hours_per_week": float(row["hours_per_week"]),
                    "weeks_available": int(row["weeks_available"]),
                    "team_size": int(row["team_size"]),
                    "compute": row["compute"].strip(), "goal": row["goal"].strip(),
                    "interests": _list(row.get("interests", ""), ";"),
                },
            }  # fmt: skip
            GoldenCase.model_validate(case)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'case'}: {e['msg']}"[:160]
                for e in exc.errors()[:4]
            )
            errors.append(f"{case_id}: {problems}")
            continue
        except (KeyError, ValueError) as exc:
            errors.append(f"{case_id}: {exc}")
            continue
        cases.append(case)
    return {"schema_version": 1, "dataset_id": dataset_id, "cases": cases}, errors, unfilled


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
    """One blank row per case. The tool never fills a reviewer column.

    Rows come in a fixed pseudo-random order, not plan order, so the position of a case does
    not hint at which situation it was written to exercise. Case ids still identify the plan;
    labellers must not look them up.
    """
    rows = []
    shuffled = sorted(cases.cases, key=lambda c: hashlib.sha256(c.case_id.encode()).hexdigest())
    for case in shuffled:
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


def _gate(value: str, field: str) -> str | None:
    folded = value.strip().casefold()
    if not folded:
        return None
    if folded not in {"pass", "fail"}:
        raise ValueError(f"{field} must be pass or fail")
    return folded


def parse_label(row: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    """Validate one reviewer row. Returns the label and consistency warnings (not errors).

    Compulsory: reviewer, labelled_blind, expected_verdict, reasoning. Every ``opt_`` cell may
    stay blank; a filled one is validated, and gate and verdict contradictions only warn.
    """
    try:
        verdict = Decision(row["expected_verdict"].strip().upper().replace(" ", "_"))
    except ValueError:
        raise ValueError(
            "expected_verdict must be GO, PIVOT, NO-GO or INSUFFICIENT_EVIDENCE"
        ) from None
    if not row.get("reasoning", "").strip():
        raise ValueError("reasoning is required")
    # yes or no is compulsory and honest. A "no" label is accepted and kept, but it is a reviewed
    # reference, not an independent judgment, and merge() says so.
    blind = _flag(row.get("labelled_blind", ""), "labelled_blind")
    scores: dict[str, float | None] = {}
    for d in DIMENSIONS:
        raw = row.get(f"opt_score_{d}", "").strip()
        value = float(raw) if raw else None
        if value is not None and (not 0 <= value <= 5 or (value * 2) % 1):
            raise ValueError(f"opt_score_{d} must be 0 to 5 in steps of 0.5")
        scores[d] = value
    raw_conf = row.get("opt_confidence", "").strip()
    confidence = float(raw_conf) if raw_conf else None
    if confidence is not None and not 0 <= confidence <= 1:
        raise ValueError("opt_confidence must be between 0 and 1")
    gates: dict[str, str | None] = {
        "evidence": _gate(row.get("opt_evidence_gate", ""), "opt_evidence_gate"),
        "feasibility": _gate(row.get("opt_feasibility_gate", ""), "opt_feasibility_gate"),
        "risk_blocker": row.get("opt_risk_blocker", "").strip() or None,
        "duplicate_product": row.get("opt_duplicate_product", "").strip() or None,
    }
    label: dict[str, Any] = {
        "reviewer": row["reviewer"].strip(),
        "verdict": verdict.value,
        "blind": blind,
        "reasoning": row["reasoning"].strip()[:1500],
        "optional": {
            "scores": scores,
            "confidence": confidence,
            "gates": gates,
            "borderline": _flag(row.get("opt_borderline", ""), "opt_borderline", default=False),
        },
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
            label, _ = parse_label(row | {"labelled_blind": "no"})  # joint, after seeing both
        except (KeyError, ValueError) as exc:
            errors.append(f"{case_id} (reconciliation): {exc}")
            continue
        final[case_id] = (
            label
            | {
                "reconciled_by": authors,
                "note": row["reconciliation_note"].strip()[:1500],
            }
            | {
                k: row[k].strip()[:1500]
                for k in ("approval_provenance", "human_override")
                if row.get(k, "").strip()
            }
        )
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
                "goal": case.profile["goal"],
                "labels": mine,
                "reconciliation": final.get(case.case_id),
                "status": status,
                "reconciled_decision": decision,
            }
        )
    measures = {
        "double_labelled": len(pairs),
        "verdict_agreement": round(sum(a == b for a, b in pairs) / len(pairs), 3)
        if pairs
        else None,
        "verdict_kappa": kappa(pairs),
    }
    independent = all(x["blind"] for c in out_cases for x in c["labels"])
    agreement: dict[str, Any] = {"independent": independent}
    if independent:
        agreement |= measures
    else:
        # Reviewers who saw a draft, each other's label or a model first agree partly because
        # they share a source: the numbers describe the sheets and are NOT inter-reviewer
        # reliability.
        agreement |= {
            "reliability": None,
            "note": "At least one label was not blind, so agreement and kappa say nothing "
            "about inter-reviewer reliability.",
            "concordance_not_reliability": measures,
        }
    settled = [c for c in out_cases if c["reconciled_decision"]]
    agreement["agreement_with_reconciled"] = {
        who: sum(
            1
            for c in settled
            for x in c["labels"]
            if x["reviewer"] == who and x["verdict"] == c["reconciled_decision"]
        )
        for who in sorted({x["reviewer"] for c in out_cases for x in c["labels"]})
    }
    agreement["status"] = dict(Counter(c["status"] for c in out_cases))
    agreement["reconciled_verdicts"] = dict(Counter(c["reconciled_decision"] for c in settled))
    result = {"schema": SCHEMA, "dataset_id": cases.dataset_id, "cases": out_cases}
    return result | {"agreement": agreement}, errors, warnings


def score_check(
    labels: dict[str, Any], reviewer: str, thresholds: Thresholds | None = None
) -> list[dict[str, Any]]:
    """One reviewer's optional dimension scores run through the M11 weights and thresholds.

    Only a reference for a human: it never decides a verdict, and it only covers the cases where
    that reviewer recorded all six scores. Hard gates (evidence, feasibility, risk, duplicate) and
    the confidence threshold are not scoring, so a case that a gate settles can differ legitimately.
    """
    limits = thresholds or Thresholds()
    rows = []
    for case in labels["cases"]:
        mine = next((x for x in case["labels"] if x["reviewer"] == reviewer), None)
        if mine is None:
            continue
        given = mine["optional"]["scores"]
        if any(given[d] is None for d in DIMENSIONS):
            continue
        goal = Goal(case["goal"])
        weights = DEFAULT_WEIGHTS[goal]
        score = float(
            sum((Fraction(str(given[d])) * weights[Dimension(d)] for d in DIMENSIONS), Fraction(0))
            / MAX_SCORE
        )
        floors = [d.value for d in GO_FLOOR_DIMENSIONS if given[d.value] < limits.floor]
        if score >= limits.T_go and not floors:
            implied = "GO"
        elif score >= limits.T_no:
            implied = "PIVOT"
        else:
            implied = "NO-GO"
        confidence = mine["optional"]["confidence"]
        if confidence is not None and confidence < limits.confidence:
            implied = "INSUFFICIENT_EVIDENCE"
        decision = case["reconciled_decision"]
        rows.append(
            {
                "case_id": case["case_id"],
                "goal": goal.value,
                "weighted_score": round(score, 2),
                "below_floor": floors,
                "confidence": confidence,
                "score_implied_verdict": implied,
                "reconciled_decision": decision,
                "matches": implied == decision,
            }
        )
    return rows


def reconciliation_rows(
    approved: Iterable[dict[str, str]], overrides: Iterable[str] = ()
) -> tuple[list[dict[str, str]], list[str]]:
    """Turn an approved-reconciliation file into joint rows for merge(). Never changes a verdict.

    Only rows both people approved are used. The submitted notes of both reviewers and the
    approval provenance are carried over, and the cases named in ``overrides`` are flagged as
    human judgment overrides.
    """
    flagged = set(overrides)
    rows, problems = [], []
    for row in approved:
        case_id = row.get("case_id", "")
        if row.get("rafay_approval", "").strip().upper() != "APPROVED":
            problems.append(f"{case_id}: not approved")
            continue
        verdict, proposed = row.get("final_verdict", ""), row.get("proposed_verdict", "")
        if verdict != proposed:
            problems.append(f"{case_id}: final verdict {verdict} differs from the proposal")
            continue
        notes = [row.get("proposed_reconciliation_note", "").strip()]
        if row.get("rafay_original_reconciliation_note", "").strip():
            notes.append("Original note: " + row["rafay_original_reconciliation_note"].strip())
        override = (
            "approved human judgment override: the verdict differs from the one implied by the "
            "recorded weighted score"
            if case_id in flagged
            else ""
        )
        rows.append(
            {
                "case_id": case_id,
                "reviewer": "momin+rafay",
                "labelled_blind": "no",
                "expected_verdict": verdict,
                "reasoning": row.get("proposed_reconciliation_note", "").strip()
                or "submitted verdicts agree",
                "reconciliation_note": " | ".join(n for n in notes if n),
                "approval_provenance": row.get("approval_provenance", "").strip(),
                "human_override": override,
            }
        )
    return rows, problems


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


def _case_summary(items: list[dict[str, str]]) -> dict[str, Any]:
    """Counts the way M11's evidence gate does: independent sources are distinct cards."""
    sources = {e["evidence_id"].split("#")[0] for e in items}
    platforms = sorted({e["source"] for e in items})
    return {
        "items": len(items),
        "independent_sources": len(sources),
        "platforms": platforms,
        "distinct_urls": len({e["url"] for e in items}),
        "evidence_gate": "pass" if len(sources) >= 3 and len(platforms) >= 2 else "fail",
    }


def evidence_summary(pack: dict[str, list[dict[str, str]]]) -> dict[str, dict[str, Any]]:
    """Counts only (no quotes): how many items each case retrieved and from which platforms.

    Authors use it to check that a slot written to be thin or strong actually retrieves that
    way. It is a planning aid for the author, never shown to a labeller.
    """
    return {case_id: _case_summary(items) for case_id, items in sorted(pack.items())}


def slot_progress(rows: Iterable[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Filled and empty slots per author, so an unfinished set is never reported as finished."""
    table: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = table.setdefault(
            row.get("author", "").strip() or "unassigned", {"filled": [], "empty": []}
        )
        entry["filled" if row.get("idea_text", "").strip() else "empty"].append(row["case_id"])
    return table


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("slots", help="write the blank 24-slot sheet that authors fill in")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("import-slots", help="validate a filled slot sheet into cases.json")
    p.add_argument("slots", type=Path)
    p.add_argument("--dataset-id", default="golden-v1")
    p.add_argument("--out", type=Path, required=True)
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
    p = sub.add_parser("scores", help="weighted score and implied verdict per reviewer scores")
    p.add_argument("labels", type=Path)
    p.add_argument("--reviewer", required=True)
    p = sub.add_parser("reconcile-import", help="approved reconciliation file -> merge input")
    p.add_argument("approved", type=Path)
    p.add_argument("--override", action="append", default=[], metavar="CASE_ID")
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
    if args.command == "reconcile-import":
        rows, problems = reconciliation_rows(_read(args.approved), args.override)
        for line in problems:
            print("error:", line)
        if problems:
            raise SystemExit(f"{len(problems)} row(s) need fixing; nothing written.")
        with outside_repo(args.out).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"{len(rows)} approved reconciliation row(s) -> {args.out}")
        return
    if args.command == "scores":
        merged = json.loads(args.labels.read_text(encoding="utf-8"))
        checked = score_check(merged, args.reviewer)
        print(json.dumps(checked, indent=2))
        print(
            f"{sum(bool(r['matches']) for r in checked)} of {len(checked)} implied verdicts match"
        )
        return
    if args.command == "slots":
        with args.out.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=SLOT_COLUMNS)
            writer.writeheader()
            writer.writerows(plan_rows())
        print(f"{len(plan_rows())} blank slots -> {args.out}")
        return
    if args.command == "import-slots":
        with args.slots.open(encoding="utf-8-sig", newline="") as handle:
            slot_rows = list(csv.DictReader(handle))
        data, errors, unfilled = cases_from_slots(slot_rows, args.dataset_id)
        for line in errors:
            print("error:", line)
        if errors:
            raise SystemExit(f"{len(errors)} slot(s) need fixing; nothing written.")
        try:
            GoldenCases.model_validate(data)  # distinct ideas; holdout never a variant of tuning
        except ValueError as exc:
            raise SystemExit(f"error: {exc}") from None
        args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        filled = len(data["cases"])
        print(f"{filled} of {filled + len(unfilled)} slots filled -> {args.out}")
        for author, entry in sorted(slot_progress(slot_rows).items()):
            print(f"  {author}: {len(entry['filled'])} filled, {len(entry['empty'])} empty")
        if unfilled:
            print("still empty:", ", ".join(unfilled))
            print("INCOMPLETE: the golden set is not finished until all 24 slots are filled.")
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
        for case_id, info in evidence_summary(pack).items():
            print(f"  {case_id}: {info['items']} item(s), {info['independent_sources']} source(s), "
                  f"platforms {', '.join(info['platforms']) or 'none'}, "
                  f"evidence gate {info['evidence_gate']}")  # fmt: skip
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
