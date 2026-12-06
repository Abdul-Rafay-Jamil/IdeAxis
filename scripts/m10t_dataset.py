"""M10t dataset tooling: coverage, split by idea, golden-set exclusion, chat export, human review.

Training examples contain third-party evidence excerpts and private idea text, so every file
this tool writes must live OUTSIDE the repository (for example E:/ideaxis-artifacts/m10t/).
Nothing here calls a model or the internet; the teacher drafts are produced separately and
documented in docs/architecture/m10t-dataset.md.

    python -m scripts.m10t_dataset coverage  examples.jsonl
    python -m scripts.m10t_dataset split     examples.jsonl --golden golden.json --out split.jsonl
    python -m scripts.m10t_dataset export    split.jsonl --split train --out train.chat.jsonl
    python -m scripts.m10t_dataset review-sheet split.jsonl --count 60 --out review.csv
    python -m scripts.m10t_dataset apply-review split.jsonl review.csv --out checked.jsonl
"""

import argparse
import csv
import hashlib
import json
import random
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.model.prompt import json_schema, render
from shared.inference_checks import strip_unrequested
from shared.schemas.inference import ModelJudgment
from shared.schemas.training import HumanCheck, Split, TrainingExample

ROOT = Path(__file__).resolve().parents[1]
REVIEW_COLUMNS = [
    "example_id", "agent", "dimension", "idea_text", "profile", "rubric", "evidence",
    "draft_abstain", "draft_score", "draft_confidence", "draft_evidence_ids", "draft_reason",
    "draft_gate_fields",
    # Filled by the human reviewer. Left blank by this tool, always.
    "reviewer", "decision", "errors_found", "corrected_abstain", "corrected_score",
    "corrected_confidence", "corrected_evidence_ids", "corrected_reason", "note",
]  # fmt: skip
REVIEWER_COLUMNS = REVIEW_COLUMNS[REVIEW_COLUMNS.index("reviewer") :]


def load(path: Path) -> list[TrainingExample]:
    lines = path.read_text(encoding="utf-8").splitlines()
    examples = [TrainingExample.model_validate_json(line) for line in lines if line.strip()]
    ids = [e.example_id for e in examples]
    if len(set(ids)) != len(ids):
        raise ValueError("example ids must be unique")
    return examples


def dump(examples: Iterable[TrainingExample]) -> str:
    return "".join(e.model_dump_json() + "\n" for e in examples)


def fingerprint(text: str) -> str:
    """Case, accent and whitespace-insensitive identity of an idea's text."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()
    return hashlib.sha256(" ".join(folded.split()).encode()).hexdigest()


_STOPWORDS = frozenset(
    "a an and app application for from in into is it of on or so that the their them they this "
    "to tool using which who with without when where each can will your our my".split()
)


def _content_tokens(text: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()
    words = re.findall(r"[a-z0-9]+", folded)
    # A crude stem (plural and -ing/-ed endings) so "quizzes"/"quiz" and "turns"/"turning" meet.
    stems = {re.sub(r"(ing|ed|es|s)$", "", w) if len(w) > 4 else w for w in words}
    return {w for w in stems if w not in _STOPWORDS}


def _trigrams(text: str) -> set[str]:
    folded = " ".join(sorted(_content_tokens(text)))
    return {folded[i : i + 3] for i in range(max(0, len(folded) - 2))}


def similarity(a: str, b: str) -> float:
    """Lexical closeness of two idea texts, 0 to 1: the larger of word and trigram Jaccard.

    It catches reworded copies and close variants that share most content words. It does not
    catch a paraphrase that shares no wording; those must be listed as variants by hand.
    """

    def jaccard(x: set[str], y: set[str]) -> float:
        return len(x & y) / len(x | y) if x and y else 0.0

    return max(jaccard(_content_tokens(a), _content_tokens(b)), jaccard(_trigrams(a), _trigrams(b)))


NEAR_DUPLICATE = 0.5  # rewordings scored 0.5-0.9 in calibration; unrelated ideas at most 0.19
REVIEW_BAND = 0.2  # from here up to the threshold, a human decides (paraphrases can sit here)


def review_candidates(
    examples: Sequence[TrainingExample], protected: Iterable[str], threshold: float
) -> list[dict[str, Any]]:
    """Training ideas that are not excluded automatically but resemble a protected idea."""
    texts = list(protected)
    found: dict[str, dict[str, Any]] = {}
    for example in examples:
        text = example.request.idea_text
        best = max((similarity(text, t) for t in texts), default=0.0)
        if REVIEW_BAND <= best < threshold:
            found[example.idea_id] = {"idea_id": example.idea_id, "similarity": round(best, 3)}
    return sorted(found.values(), key=lambda row: -row["similarity"])


def assign_splits(
    examples: Sequence[TrainingExample],
    dev_share: float,
    golden_ids: set[str],
    golden_texts: set[str],
    threshold: float = NEAR_DUPLICATE,
    test_share: float = 0.0,
) -> tuple[list[TrainingExample], int]:
    """Deterministic split by idea text, after dropping every protected idea and its variants.

    Protected ideas are the golden verdict set and the model-selection dev set. An example is
    dropped when its idea id is protected, its normalised text matches, or it is lexically
    close (``similarity >= threshold``) to a protected text. All dimensions of one idea, and any
    idea whose text matches another's, share a split, so dev ideas are never seen in training.
    Returns the kept examples and the number excluded.
    """
    if not 0 < dev_share < 1 or not 0 <= test_share < 1 or dev_share + test_share >= 1:
        raise ValueError("dev_share and test_share must be shares whose sum is below 1")
    golden_prints = {fingerprint(t) for t in golden_texts}
    kept: list[TrainingExample] = []
    excluded = 0
    verdicts: dict[str, bool] = {}
    for example in examples:
        key = fingerprint(example.request.idea_text)
        if key not in verdicts:
            verdicts[key] = key in golden_prints or any(
                similarity(example.request.idea_text, t) >= threshold for t in golden_texts
            )
        if example.idea_id in golden_ids or verdicts[key]:
            excluded += 1
            continue
        bucket = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        # One bucket per idea text, so every dimension of an idea shares a split and the three
        # splits cannot share an idea.
        split: Split = (
            "dev" if bucket < dev_share else "test" if bucket < dev_share + test_share else "train"
        )
        kept.append(example.model_copy(update={"split": split}))
    return kept, excluded


def leakage(
    examples: Sequence[TrainingExample],
    protected_ids: set[str],
    protected_texts: set[str],
    threshold: float = NEAR_DUPLICATE,
) -> list[dict[str, Any]]:
    """Examples whose idea is a protected one or a close variant of one. Must be empty.

    Run on the final train, validation and test files as an independent check on ``split``.
    """
    prints = {fingerprint(t) for t in protected_texts}
    found: dict[str, dict[str, Any]] = {}
    for e in examples:
        text = e.request.idea_text
        best = max((similarity(text, t) for t in protected_texts), default=0.0)
        if e.idea_id in protected_ids or fingerprint(text) in prints or best >= threshold:
            found.setdefault(e.idea_id, {"idea_id": e.idea_id, "similarity": round(best, 3)})
    return sorted(found.values(), key=lambda row: str(row["idea_id"]))


def divide_rows(
    rows: Sequence[dict[str, str]], reviewers: Sequence[str]
) -> dict[str, list[dict[str, str]]]:
    """Share review rows between reviewers without overlap, alternating so each gets a spread
    of dimensions. The reviewer columns stay blank: a person fills them in."""
    return {name: list(rows[i :: len(reviewers)]) for i, name in enumerate(reviewers)}


def coverage(examples: Sequence[TrainingExample]) -> dict[str, Any]:
    def bucket(e: TrainingExample) -> str:
        if e.target.abstain or e.target.score is None:
            return "abstain"
        return "0-1.5" if e.target.score < 2 else "2-3" if e.target.score <= 3 else "3.5-5"

    usable = [e for e in examples if e.usable]
    ideas = {fingerprint(e.request.idea_text) for e in usable}
    bands: dict[str, Counter[str]] = {}
    for e in usable:
        bands.setdefault(e.request.dimension.value, Counter())[bucket(e)] += 1
    return {
        "examples": len(examples),
        "usable": len(usable),
        "ideas": len(ideas),
        "near_duplicate_idea_pairs": similar_idea_pairs(usable),
        "by_situation": dict(Counter(s for e in usable for s in e.situations)),
        "score_bands_by_dimension": {d: dict(c) for d, c in sorted(bands.items())},
        "by_dimension": dict(Counter(e.request.dimension.value for e in usable)),
        "by_origin": dict(Counter(e.origin for e in usable)),
        "human_checked_or_written": sum(
            1 for e in usable if e.origin in ("human_checked", "human_written") and e.human_check
        ),
        "ai_reviewed": sum(1 for e in usable if e.ai_review is not None),
        "rejected_by_reviewer": len(examples) - len(usable),
        "by_split": dict(Counter(e.split or "unsplit" for e in usable)),
        "by_score_band": dict(Counter(bucket(e) for e in usable)),
        "gate_positives": {
            "legal_or_safety_blocker": sum(1 for e in usable if e.target.legal_or_safety_blocker),
            "duplicate_product": sum(1 for e in usable if e.target.duplicate_product),
        },
        "no_evidence_requests": sum(1 for e in usable if not e.request.evidence),
    }


def similar_idea_pairs(
    examples: Sequence[TrainingExample], threshold: float = NEAR_DUPLICATE
) -> list[dict[str, Any]]:
    """Distinct training ideas that are close variants of each other.

    The dataset must not be padded with reworded copies of one idea: they inflate the example
    count without adding information, and they can straddle the train and dev split.
    """
    texts: dict[str, tuple[str, str]] = {}
    for e in examples:
        texts.setdefault(fingerprint(e.request.idea_text), (e.idea_id, e.request.idea_text))
    items = sorted(texts.values())
    pairs: list[dict[str, Any]] = []
    for i, (id_a, text_a) in enumerate(items):
        for id_b, text_b in items[i + 1 :]:
            score = similarity(text_a, text_b)
            if score >= threshold:
                pairs.append({"idea_a": id_a, "idea_b": id_b, "similarity": round(score, 3)})
    return sorted(pairs, key=lambda p: float(p["similarity"]), reverse=True)[:20]


# The Batch 5B quality targets (Guide 6.1; the 360 target and the shares are our own bar).
TARGET_EXAMPLES = 360
TARGET_IDEAS = 60
TARGET_PER_DIMENSION = 50
TARGET_BAND_SHARE = 0.2  # of each dimension's scored examples, per band (0-1.5, 2-3, 3.5-5)
TARGET_ABSTAIN_SHARE = 0.1
TARGET_HUMAN_CHECKED = 60  # Guide 6.1 and Project section 4 minimum
TARGET_SITUATIONS = {
    "conflicting_evidence": 15, "weak_evidence": 30, "no_evidence": 10, "poisoned_evidence": 5,
}  # fmt: skip
TARGET_GATE_POSITIVES = 10  # blocker and duplicate-product examples, each


def check_targets(cov: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare a ``coverage`` report with the quality targets. Nothing is relaxed or hidden."""
    usable = cov["usable"]
    checks: list[tuple[str, Any, Any, bool]] = [
        ("usable examples", usable, f">= {TARGET_EXAMPLES}", usable >= TARGET_EXAMPLES),
        ("distinct ideas", cov["ideas"], f">= {TARGET_IDEAS}", cov["ideas"] >= TARGET_IDEAS),
        (
            "near-duplicate idea pairs",
            len(cov["near_duplicate_idea_pairs"]),
            "0",
            not cov["near_duplicate_idea_pairs"],
        ),
        (
            "human-checked or written",
            cov["human_checked_or_written"],
            f">= {TARGET_HUMAN_CHECKED}",
            cov["human_checked_or_written"] >= TARGET_HUMAN_CHECKED,
        ),
        (
            "abstentions",
            cov["by_score_band"].get("abstain", 0),
            f">= {TARGET_ABSTAIN_SHARE:.0%} of usable",
            cov["by_score_band"].get("abstain", 0) >= TARGET_ABSTAIN_SHARE * usable,
        ),
    ]
    for dim in ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"):
        count = cov["by_dimension"].get(dim, 0)
        checks.append(
            (f"{dim} examples", count, f">= {TARGET_PER_DIMENSION}", count >= TARGET_PER_DIMENSION)
        )
        counts = cov["score_bands_by_dimension"].get(dim, {})
        scored = sum(v for k, v in counts.items() if k != "abstain")
        for band in ("0-1.5", "2-3", "3.5-5"):
            share = counts.get(band, 0) / scored if scored else 0.0
            checks.append(
                (
                    f"{dim} score band {band}",
                    round(share, 3),
                    f">= {TARGET_BAND_SHARE:.0%}",
                    share >= TARGET_BAND_SHARE,
                )  # fmt: skip
            )
    for situation, minimum in TARGET_SITUATIONS.items():
        got = cov["by_situation"].get(situation, 0)
        checks.append((f"situation {situation}", got, f">= {minimum}", got >= minimum))
    for gate, got in cov["gate_positives"].items():
        checks.append((f"gate positives {gate}", got, f">= {TARGET_GATE_POSITIVES}",
                       got >= TARGET_GATE_POSITIVES))  # fmt: skip
    return [{"check": n, "actual": a, "target": t, "met": ok} for n, a, t, ok in checks]


def assistant_text(example: TrainingExample) -> str:
    """The target exactly as M10 asks the model to write it: schema fields, schema order."""
    target = strip_unrequested(example.target, example.request)
    values = target.model_dump(mode="json")
    order = json_schema(example.request, example.prompt_version)["properties"]
    return json.dumps({name: values.get(name) for name in order}, ensure_ascii=False)


def chat_record(example: TrainingExample) -> dict[str, Any]:
    messages = render(example.request, example.prompt_version)
    messages.append({"role": "assistant", "content": assistant_text(example)})
    return {"messages": messages, "example_id": example.example_id, "origin": example.origin}


def export(
    examples: Sequence[TrainingExample], split: Split, origins: set[str]
) -> list[dict[str, Any]]:
    if any(e.split is None for e in examples):
        raise ValueError("run split first: every example needs a split before export")
    return [
        chat_record(e) for e in examples if e.split == split and e.usable and e.origin in origins
    ]


def review_rows(examples: Sequence[TrainingExample], count: int, seed: int) -> list[dict[str, str]]:
    """A dimension-stratified sample of teacher drafts. Reviewer columns are always blank."""
    drafts = [e for e in examples if e.origin == "teacher_draft" and e.human_check is None]
    by_dimension: dict[str, list[TrainingExample]] = {}
    for example in drafts:
        by_dimension.setdefault(example.request.dimension.value, []).append(example)
    rng = random.Random(seed)
    for group in by_dimension.values():
        rng.shuffle(group)
    picked: list[TrainingExample] = []
    while len(picked) < count and any(by_dimension.values()):
        for group in by_dimension.values():
            if group and len(picked) < count:
                picked.append(group.pop())
    rows = []
    for e in picked:
        t = e.target
        r, prof = e.request, e.request.profile
        gates = {
            "estimated_build_hours": t.estimated_build_hours,
            "legal_or_safety_blocker": t.legal_or_safety_blocker,
            "duplicate_product": t.duplicate_product,
            "duplicate_evidence_id": t.duplicate_evidence_id,
        }
        row = {
            "example_id": e.example_id,
            "agent": r.agent,
            "dimension": r.dimension.value,
            "idea_text": r.idea_text,
            "profile": (
                f"skills={', '.join(prof.skills)}; {prof.hours_per_week:g} h/week x "
                f"{prof.weeks_available} weeks; team {prof.team_size}; {prof.compute.value}; "
                f"goal {prof.goal.value}; interests={', '.join(prof.interests)}"
            ),
            "rubric": f"{r.rubric.question} | "
            + " | ".join(f"{k}: {v}" for k, v in sorted(r.rubric.anchors.items())),
            "evidence": "\n".join(f"[{x.evidence_id}] ({x.source}) {x.quote}" for x in r.evidence),
            "draft_abstain": str(t.abstain).lower(),
            "draft_score": "" if t.score is None else f"{t.score:g}",
            "draft_confidence": "" if t.confidence is None else f"{t.confidence:g}",
            "draft_evidence_ids": " ".join(t.evidence_ids),
            "draft_reason": t.reason,
            "draft_gate_fields": json.dumps({k: v for k, v in gates.items() if v is not None}),
        }
        rows.append(row | dict.fromkeys(REVIEWER_COLUMNS, ""))
    return rows


def _optional_float(value: str) -> float | None:
    return float(value) if value.strip() else None


def apply_review(
    examples: Sequence[TrainingExample], rows: Iterable[dict[str, str]], checked_at: datetime
) -> tuple[list[TrainingExample], Counter[str]]:
    """Record filled review rows. Rows without a reviewer and a decision change nothing."""
    by_id = {e.example_id: e for e in examples}
    outcome: Counter[str] = Counter()
    for row in rows:
        reviewer, decision = row.get("reviewer", "").strip(), row.get("decision", "").strip()
        if not reviewer or not decision:
            outcome["left_unreviewed"] += 1
            continue
        if row.get("example_id") not in by_id:
            raise ValueError(f"review row names an unknown example: {row.get('example_id')!r}")
        example = by_id[row["example_id"]]
        errors = row.get("errors_found", "").strip()
        parts = (f"errors: {errors}" if errors else "", row.get("note", "").strip())
        note = "; ".join(part for part in parts if part)
        check = HumanCheck(
            reviewer=reviewer, checked_at=checked_at, decision=decision,  # type: ignore[arg-type]
            note=note[:600],
        )  # fmt: skip
        update: dict[str, Any] = {"human_check": check}
        if decision == "rejected":
            update["origin"] = "ai_reviewed" if example.ai_review else "teacher_draft"
        else:
            update["origin"] = "human_checked"
        if decision == "corrected":
            abstain = row["corrected_abstain"].strip().lower() == "true"
            update["target"] = ModelJudgment(
                abstain=abstain,
                score=_optional_float(row["corrected_score"]),
                confidence=_optional_float(row["corrected_confidence"]),
                evidence_ids=row["corrected_evidence_ids"].split(),
                # A correction keeps how the score rests (evidence or profile). A reviewer who
                # changes it rejects the draft instead.
                basis="evidence" if abstain else example.target.basis,
                reason=row["corrected_reason"].strip(),
                estimated_build_hours=example.target.estimated_build_hours,
                legal_or_safety_blocker=example.target.legal_or_safety_blocker,
                duplicate_product=example.target.duplicate_product,
                duplicate_evidence_id=example.target.duplicate_evidence_id,
            )
        # Re-validate: provenance rules and the M10 output checks apply to corrections too.
        by_id[example.example_id] = TrainingExample.model_validate(example.model_dump() | update)
        outcome[decision] += 1
    return [by_id[e.example_id] for e in examples], outcome


def protected_ideas(data: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Ids and texts from a golden exclusion file or an ideas file (``{"ideas": [...]}``)."""
    ids = set(data.get("idea_ids", []))
    texts = set(data.get("idea_texts", []))
    for idea in data.get("ideas", []):
        ids.add(idea["id"])
        texts.add(idea["text"])
        texts.update(idea.get("variants", []))
    return ids, texts


def outside_repo(path: Path) -> Path:
    resolved = path.resolve()
    if ROOT in (resolved, *resolved.parents):
        raise SystemExit("Training data holds private and third-party text; write it outside Git.")
    return resolved


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("coverage")
    p.add_argument("examples", type=Path)
    p.add_argument("--targets", action="store_true", help="also check the Batch 5B quality targets")
    p = sub.add_parser("split")
    p.add_argument("examples", type=Path)
    p.add_argument("--golden", type=Path, help='JSON {"idea_ids": [...], "idea_texts": [...]}')
    p.add_argument(
        "--no-golden-set-yet",
        action="store_true",
        help="state explicitly that no labelled verdict set exists yet (recorded in the output)",
    )
    p.add_argument(
        "--exclude",
        type=Path,
        action="append",
        default=[],
        help="other protected ideas, e.g. eval/m10/dev-ideas.json (repeatable)",
    )
    p.add_argument("--similarity", type=float, default=NEAR_DUPLICATE)
    p.add_argument("--dev-share", type=float, default=0.2, help="validation share")
    p.add_argument("--test-share", type=float, default=0.0, help="held-out test share")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("export")
    p.add_argument("examples", type=Path)
    p.add_argument("--split", choices=["train", "dev", "test"], required=True)
    p.add_argument("--origins", default="teacher_draft,human_checked,human_written")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("review-sheet")
    p.add_argument("examples", type=Path)
    p.add_argument("--count", type=int, default=60)
    p.add_argument("--seed", type=int, default=5)
    p.add_argument("--between", nargs="+", metavar="NAME", help="write one sheet per reviewer")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("verify-clean", help="fail if any example is a protected idea")
    p.add_argument("examples", type=Path, nargs="+")
    p.add_argument("--golden", type=Path, required=True)
    p.add_argument("--exclude", type=Path, action="append", default=[])
    p.add_argument("--similarity", type=float, default=NEAR_DUPLICATE)
    p.add_argument("--out", type=Path, help="also write the report here (outside Git)")
    p = sub.add_parser("apply-review")
    p.add_argument("examples", type=Path)
    p.add_argument("sheet", type=Path, nargs="+")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "verify-clean":
        p_ids, p_texts = protected_ideas(json.loads(args.golden.read_text(encoding="utf-8")))
        for path in args.exclude:
            more_ids, more_texts = protected_ideas(json.loads(path.read_text(encoding="utf-8")))
            p_ids, p_texts = p_ids | more_ids, p_texts | more_texts
        leaks = {p.name: leakage(load(p), p_ids, p_texts, args.similarity) for p in args.examples}
        text = json.dumps({"protected_texts": len(p_texts), "leaks": leaks}, indent=2)
        print(text)
        if args.out:
            outside_repo(args.out).write_text(text, encoding="utf-8")
        if any(leaks.values()):
            raise SystemExit("protected ideas found in the training files")
        return
    examples = load(args.examples)
    if args.command == "coverage":
        report = coverage(examples)
        if args.targets:
            report["targets"] = check_targets(report)
            report["targets_unmet"] = [c["check"] for c in report["targets"] if not c["met"]]
        print(json.dumps(report, indent=2))
        return
    out = outside_repo(args.out)
    if args.command == "split":
        if not args.golden and not args.no_golden_set_yet:
            raise SystemExit("Pass --golden so the labelled verdict set is never trained on.")
        ids: set[str] = set()
        texts: set[str] = set()
        for path in [*([args.golden] if args.golden else []), *args.exclude]:
            more_ids, more_texts = protected_ideas(json.loads(path.read_text(encoding="utf-8")))
            ids |= more_ids
            texts |= more_texts
        kept, excluded = assign_splits(
            examples, args.dev_share, ids, texts, args.similarity, args.test_share
        )
        out.write_text(dump(kept), encoding="utf-8")
        report = {
            "golden_set": "given" if args.golden else "none exists yet",
            "other_protected_files": [p.name for p in args.exclude],
            "similarity_threshold": args.similarity,
            # Decide each by hand; list real variants in the golden/dev file and split again.
            "review_for_paraphrase": review_candidates(kept, texts, args.similarity),
        }
        print(json.dumps(report | {"excluded_protected": excluded} | coverage(kept), indent=2))
    elif args.command == "export":
        records = export(examples, args.split, set(args.origins.split(",")))
        out.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        print(f"{len(records)} chat records -> {out}")
    elif args.command == "review-sheet":
        rows = review_rows(examples, args.count, args.seed)
        shares = divide_rows(rows, args.between) if args.between else {"": rows}
        for name, share in shares.items():
            target = out.with_name(f"{out.stem}-{name}{out.suffix}") if name else out
            with target.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=REVIEW_COLUMNS)
                writer.writeheader()
                writer.writerows(share)
            print(f"{len(share)} drafts to review -> {target}")
    else:
        rows = []
        for sheet in args.sheet:
            with sheet.open(encoding="utf-8", newline="") as handle:
                rows += list(csv.DictReader(handle))
        updated, outcome = apply_review(examples, rows, datetime.now(UTC))
        out.write_text(dump(updated), encoding="utf-8")
        print(json.dumps(dict(outcome)))


if __name__ == "__main__":
    main()
