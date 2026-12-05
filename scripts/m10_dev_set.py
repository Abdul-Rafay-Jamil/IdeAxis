"""Blind human labels for the M10 model-selection development set (not the golden verdict set).

Two private files per developer, built from the exact M10 requests in a dev bundle. Neither
shows any model output:

* ``brief``: one read-only Markdown file with the six rubrics once, then each idea with its
  profile, its evidence (read once) and the dimensions to judge.
* ``sheet``: one CSV row per IDEA (not per request) with one cell per dimension.

    python -m scripts.m10_kaggle_bundle --ideas eval/m10/dev-ideas.json \
        --name ideaxis-m10-dev-bundle --out E:/ideaxis-artifacts/m10/dev
    python -m scripts.m10_dev_set brief E:/.../ideaxis-m10-dev-bundle.zip --out E:/.../dev-brief.md
    python -m scripts.m10_dev_set sheet E:/.../ideaxis-m10-dev-bundle.zip \
        --out E:/.../dev-<handle>.csv
    python -m scripts.m10_dev_set apply E:/.../ideaxis-m10-dev-bundle.zip \
        E:/.../dev-momin.csv E:/.../dev-rafay.csv [--reconciled E:/.../dev-reconciled.csv] \
        --out eval/m10/dev-labels.json

Every dimension of one idea sees the same evidence (checked on the bundle). A dimension that the
scorers never send to the model, because no evidence was retrieved for the idea, is pre-marked
``n/a`` and is not judged. The brief and sheets hold third-party excerpts, so they are written
OUTSIDE Git. The labels file holds request keys, scores, handles and short notes only, so it
may be committed; keep notes free of quotes from the evidence.

``labelled_blind`` is compulsory and must be an honest ``yes`` or ``no``. ``no`` (the reviewer
saw a draft or a model score first) is accepted, every other check still applies, and the label
and its target are marked ``blind: false``. Agreement between labels that are not blind is
reported as ``concordance_not_reliability`` and never as inter-reviewer reliability.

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
from shared.schemas.inference import ModelScoreRequest
from shared.schemas.verdict import Dimension

SCHEMA = "ideaxis.m10.dev-labels/3"  # /3 adds ``blind`` per label and the independence flag
DIMENSIONS = [d.value for d in Dimension]
CONTEXT_COLUMNS = ["idea_id", "idea_text", "profile"]
# Compulsory: reviewer, labelled_blind and one cell per asked dimension. Optional: opt_*.
REVIEWER_COLUMNS = ["reviewer", "labelled_blind", *DIMENSIONS, "opt_evidence_situation", "opt_note"]
SITUATIONS = {"strong", "weak", "conflicting", "insufficient", "none"}
NOT_ASKED = "n/a"
_YES = {"yes", "y", "true"}
_NO = {"no", "n", "false"}


def _profile(request: ModelScoreRequest) -> str:
    p = request.profile
    return (
        f"skills={', '.join(p.skills) or 'none'}; {p.hours_per_week:g} h/week x "
        f"{p.weeks_available} weeks; team {p.team_size}; {p.compute.value}; goal {p.goal.value}; "
        f"interests={', '.join(p.interests) or 'none'}"
    )


def _by_idea(bundle: Sequence[dict[str, Any]]) -> dict[str, list[tuple[str, ModelScoreRequest]]]:
    """Requests grouped by idea, in bundle order, as (request_key, request)."""
    ideas: dict[str, list[tuple[str, ModelScoreRequest]]] = {}
    for item in bundle:
        request = ModelScoreRequest.model_validate(item["request"])
        ideas.setdefault(str(item["probe"]), []).append((str(item["request_key"]), request))
    for idea_id, requests in ideas.items():
        if len({tuple(e.evidence_id for e in r.evidence) for _, r in requests}) != 1:
            raise ValueError(f"{idea_id}: dimensions differ in evidence; use a per-request sheet")
    return ideas


def sheet_rows(bundle: Sequence[dict[str, Any]]) -> list[dict[str, str]]:
    """One row per idea. Reviewer cells are blank, except ``n/a`` for dimensions not asked."""
    rows = []
    for idea_id, requests in _by_idea(bundle).items():
        asked = {r.dimension.value for _, r in requests}
        first = requests[0][1]
        row = {"idea_id": idea_id, "idea_text": first.idea_text, "profile": _profile(first)}
        row |= dict.fromkeys(REVIEWER_COLUMNS, "")
        row |= {d: "" if d in asked else NOT_ASKED for d in DIMENSIONS}
        rows.append(row)
    return rows


def brief(bundle: Sequence[dict[str, Any]]) -> str:
    """The read-only reading material: rubrics once, then each idea with its evidence once."""
    ideas = _by_idea(bundle)
    rubrics: dict[str, ModelScoreRequest] = {}
    for requests in ideas.values():
        for _, r in requests:
            rubrics.setdefault(r.dimension.value, r)
    lines = [
        "# M10 dev set: reading brief (PRIVATE: quotes third-party text, keep outside Git)",
        "",
        "Judge every idea and dimension from the supplied evidence and the profile only. Scores "
        "are 0 to 5 in steps of 0.5, higher is better for the student. Write `abstain` when no "
        "supplied evidence bears on the dimension at all. This brief shows no model output.",
        "",
        "## Rubrics",
    ]
    for dim in DIMENSIONS:
        if dim not in rubrics:
            continue
        rubric = rubrics[dim].rubric
        lines += ["", f"### {dim} ({rubric.version})", f"{rubric.question}", ""]
        lines += [f"- **{level}**: {text}" for level, text in sorted(rubric.anchors.items())]
        lines += [f"- *note*: {g}" for g in rubric.guidance]
    lines += ["", "## Ideas"]
    for idea_id, requests in ideas.items():
        first = requests[0][1]
        asked = [r.dimension.value for _, r in requests]
        lines += [
            "",
            f"### {idea_id}",
            f"**Idea:** {first.idea_text}",
            f"**Profile:** {_profile(first)}",
            f"**Judge:** {', '.join(asked)}"
            + ("" if len(asked) == 6 else "  (others are `n/a`: no evidence was retrieved)"),
            "",
            f"**Evidence ({len(first.evidence)}):**" if first.evidence else "**Evidence:** none",
        ]
        lines += [f"- [{e.evidence_id}] ({e.source}) {e.quote}" for e in first.evidence]
        features = [
            f"{r.dimension.value}: "
            + ", ".join(f"{k}={v:g}" for k, v in sorted(r.features.items()))
            for _, r in requests
            if r.features
        ]
        if features:
            lines += ["", "**Computed features (from code, not a model):**"]
            lines += [f"- {f}" for f in features]
    return "\n".join(lines) + "\n"


def _cell(value: str, dimension: str) -> tuple[bool, float | None]:
    """(abstain, score) from one dimension cell."""
    folded = value.strip().casefold()
    if folded == "abstain":
        return True, None
    try:
        score = float(folded)
    except ValueError:
        raise ValueError(f"{dimension}: write a number 0-5 (steps of 0.5) or abstain") from None
    if not 0 <= score <= 5 or (score * 2) % 1:
        raise ValueError(f"{dimension}: score must be 0 to 5 in steps of 0.5")
    return False, score


def expand(
    bundle: Sequence[dict[str, Any]], rows: Iterable[dict[str, str]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Turn filled idea rows into per-request labels. Blank reviewer rows are skipped."""
    ideas = _by_idea(bundle)
    labels: list[dict[str, Any]] = []
    errors: list[str] = []
    for row in rows:
        reviewer = row.get("reviewer", "").strip()
        if not reviewer:
            continue  # not labelled yet
        idea_id = row.get("idea_id", "")
        if idea_id not in ideas:
            errors.append(f"{idea_id}: not in this bundle")
            continue
        blind_text = row.get("labelled_blind", "").strip().casefold()
        if blind_text not in _YES | _NO:
            errors.append(f"{idea_id} ({reviewer}): labelled_blind must be yes or no")
            continue
        first = ideas[idea_id][0][1]
        if row.get("idea_text", first.idea_text) != first.idea_text or row.get(
            "profile", _profile(first)
        ) != _profile(first):
            errors.append(f"{idea_id} ({reviewer}): idea_text or profile differs from the bundle")
            continue
        situation = row.get("opt_evidence_situation", "").strip().casefold()
        if situation and situation not in SITUATIONS:
            errors.append(f"{idea_id} ({reviewer}): opt_evidence_situation must be one of "
                          f"{sorted(SITUATIONS)}")  # fmt: skip
            continue
        asked = {r.dimension.value: key for key, r in ideas[idea_id]}
        stray = [d for d in DIMENSIONS if d not in asked and row.get(d, "").strip() != NOT_ASKED]
        if stray:
            errors.append(f"{idea_id} ({reviewer}): {', '.join(stray)} is not asked; leave n/a")
            continue
        problems: list[str] = []
        parsed: list[dict[str, Any]] = []
        for dim, key in asked.items():
            try:
                abstain, score = _cell(row.get(dim, ""), dim)
            except ValueError as exc:
                problems.append(str(exc))
                continue
            parsed.append({
                "request_key": key, "idea_id": idea_id, "dimension": dim, "reviewer": reviewer,
                "blind": blind_text in _YES,
                "abstain": abstain, "score": score, "confidence": None,
                "evidence_situation": situation or "none",
                "reason": row.get("opt_note", "").strip()[:600],
            })  # fmt: skip
        if problems:
            errors.append(f"{idea_id} ({reviewer}): " + "; ".join(problems))
        else:
            labels += parsed
    return labels, errors


def _target(labels: list[dict[str, Any]], status: str) -> dict[str, Any]:
    scores = [x["score"] for x in labels if x["score"] is not None]
    return {
        "abstain": labels[0]["abstain"],
        "score": round(statistics.mean(scores), 2) if scores else None,
        "status": status,
        "reviewers": [x["reviewer"] for x in labels],
        # A non-blind label (the reviewer saw a draft or a model score first) is a reviewed
        # development reference, not an independent judgment.
        "blind": all(x["blind"] for x in labels),
    }


def combine(
    bundle: Sequence[dict[str, Any]],
    sheets: Iterable[Iterable[dict[str, str]]],
    reconciled: Iterable[dict[str, str]] = (),
) -> tuple[dict[str, Any], list[str]]:
    """Merge filled idea sheets into the labels file. Returns it and the row errors found."""
    requests = {
        str(b["request_key"]): (b, ModelScoreRequest.model_validate(b["request"])) for b in bundle
    }
    by_key: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    for sheet in sheets:
        labels, found = expand(bundle, sheet)
        errors += found
        for label in labels:
            existing = by_key.setdefault(label["request_key"], [])
            if any(x["reviewer"] == label["reviewer"] for x in existing):
                errors.append(f"{label['idea_id']}: {label['reviewer']} labelled it twice")
                continue
            existing.append(label)
    final: dict[str, dict[str, Any]] = {}
    joint, found = expand(bundle, [r for r in reconciled if "+" in r.get("reviewer", "")])
    errors += found
    errors += [
        f"{r.get('idea_id', '')}: a reconciliation is signed by both handles, a+b"
        for r in reconciled
        if r.get("reviewer", "").strip() and "+" not in r["reviewer"]
    ]
    for label in joint:
        final[label["request_key"]] = label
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
    provisional = any(r["target"] is not None and not r["target"]["blind"] for r in rows)
    return {
        "schema": SCHEMA,
        "grade": "provisional_human_reviewed_development_reference"
        if provisional
        else "blind_human_development_reference",
        "rows": rows,
        "agreement": agreement(rows),
    }, errors


def agreement(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Inter-reviewer agreement on rows that two people labelled independently."""
    pairs = [r["labels"][:2] for r in rows if len(r["labels"]) >= 2]
    scored = [(a["score"], b["score"]) for a, b in pairs if not a["abstain"] and not b["abstain"]]
    gaps = [abs(x - y) for x, y in scored]
    measures = {
        "double_labelled": len(pairs),
        "abstain_agreement": round(
            sum(a["abstain"] == b["abstain"] for a, b in pairs) / len(pairs), 3
        )
        if pairs
        else None,
        "score_mae_between_reviewers": round(statistics.mean(gaps), 3) if gaps else None,
        "score_within_1": round(sum(g <= 1 for g in gaps) / len(gaps), 3) if gaps else None,
    }
    status = dict(Counter(r["status"] for r in rows))
    independent = all(a["blind"] and b["blind"] for a, b in pairs)
    if independent:
        return {"independent": True, **measures, "status": status}
    # Reviewers who saw the same draft agree because they share a source, so the numbers are
    # kept as a description of the sheets and are NOT reported as inter-reviewer reliability.
    return {
        "independent": False,
        "reliability": None,
        "note": "At least one label in each double-labelled row was not blind, so agreement "
        "says nothing about inter-reviewer reliability.",
        "concordance_not_reliability": measures,
        "status": status,
    }


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("brief", "sheet"):
        p = sub.add_parser(name)
        p.add_argument("bundle", type=Path)
        p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("apply")
    p.add_argument("bundle", type=Path)
    p.add_argument("sheets", type=Path, nargs="+")
    p.add_argument("--reconciled", type=Path)
    p.add_argument(
        "--require-complete",
        action="store_true",
        help="fail unless every sheet labels every idea of the bundle",
    )
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    bundle = load_bundle_rows(args.bundle)
    if any("request_key" not in b for b in bundle):
        raise SystemExit("Rebuild the bundle: rows need request_key (scripts.m10_kaggle_bundle).")
    if args.command == "brief":
        out = outside_repo(args.out)
        out.write_text(brief(bundle), encoding="utf-8")
        print(f"brief for {len(_by_idea(bundle))} idea(s) -> {out}")
    elif args.command == "sheet":
        out = outside_repo(args.out)
        # utf-8-sig so that Excel reads accents and symbols correctly.
        with out.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CONTEXT_COLUMNS + REVIEWER_COLUMNS)
            writer.writeheader()
            writer.writerows(sheet_rows(bundle))
        print(f"{len(_by_idea(bundle))} idea row(s) to label -> {out}")
    else:
        sheets = [_read(s) for s in args.sheets]
        labels, errors = combine(bundle, sheets, _read(args.reconciled) if args.reconciled else [])
        if args.require_complete:
            wanted = set(_by_idea(bundle))
            for path, sheet in zip(args.sheets, sheets, strict=True):
                labelled = [r["idea_id"] for r in sheet if r.get("reviewer", "").strip()]
                if set(labelled) != wanted or len(labelled) != len(wanted):
                    errors.append(
                        f"{path.name}: labels {len(labelled)} idea row(s), not {len(wanted)}"
                    )
        for error in errors:
            print("error:", error)
        if errors:
            raise SystemExit(f"{len(errors)} row(s) need fixing; nothing written.")
        args.out.write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(labels["agreement"], indent=2))


if __name__ == "__main__":
    main()
