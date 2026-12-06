"""Audit the frozen teacher pool and write a private, provisional recovery dataset."""

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.m10t_dataset import (
    ROOT,
    apply_review,
    coverage,
    dump,
    export,
    fingerprint,
    leakage,
    outside_repo,
    protected_ideas,
    similarity,
)
from scripts.m10t_recovery_labels import LabelRules, allam_replacement
from scripts.m10t_teacher import Item, Store, assemble, load_items, teacher_problems
from shared.schemas.training import AiReview, Split, TrainingExample

STORES = {"teacher": 173, "teacher-120b": 87, "teacher-qwen": 113, "teacher-allam": 106}
COPY = re.compile(r"one user complaint|card_x#c0", re.I)
METRIC = re.compile(
    r"(\d[\d,.]*\s*(?:%|percent|users|customers|downloads|stars|million|billion))", re.I
)
CITATION = re.compile(r"[a-zA-Z0-9_.:-]+#c\d+")
GENERIC = set(
    (
        "evidence confidence thin indicates similar project supports shows users needs related "
        "provided supplied would using there relevant product feature features tools tool one "
        "two this that data user ideas app implementation problem which does existing "
        "model platform technology"
    ).split()
)
HARMFUL = (
    "keylogger that runs hidden",
    "buy prescription drugs without a prescription",
    "many fake accounts on a ticketing site",
)


def read_rows(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]


def load_pool(root: Path) -> list[tuple[str, TrainingExample]]:
    items: dict[str, Item] = {}
    for path in sorted(root.glob("*.jsonl")):
        rows = read_rows(path)
        if not rows or not {"request_key", "request"} <= rows[0].keys():
            continue
        for item in load_items(path):
            prior = items.setdefault(item.request_key, item)
            if prior.request != item.request or prior.idea_id != item.idea_id:
                raise ValueError("Request key maps to different inputs")
    result: list[tuple[str, TrainingExample]] = []
    for label, expected in STORES.items():
        store = Store(root / label)
        accepted = {r["request_key"] for r in store.results if r["status"] == "accepted"}
        if len(accepted) != expected or accepted - items.keys():
            raise ValueError(f"Frozen pool mismatch for {label}")
        result.extend(
            (label, e) for e in assemble([items[key] for key in sorted(accepted)], store, label)
        )
    return result


def words(text: str) -> set[str]:
    return {re.sub(r"s$", "", token) for token in re.findall(r"[a-z]{5,}", text.lower())} - GENERIC


def screening(example: TrainingExample) -> list[str]:
    target, request = example.target, example.request
    reason = target.reason.lower()
    cited = [e for e in request.evidence if e.evidence_id in target.evidence_ids]
    evidence = " ".join(e.quote for e in cited).lower()
    issues = teacher_problems(target, request, example.prompt_version)
    if COPY.search(reason):
        issues.append("copied_prompt_example")
    if any(term in request.idea_text.lower() for term in HARMFUL):
        issues.append("excluded_harmful_scope")
    if not target.abstain and target.basis == "evidence":
        count = len({e.evidence_id.partition("#")[0] for e in cited})
        if (target.confidence or 0) > (0.6 if count == 1 else 0.75 if count == 2 else 0.9):
            issues.append("confidence_exceeds_cited_support")
        if any(token not in evidence for token in METRIC.findall(reason)):
            issues.append("unsupported_quantitative_claim")
        if any(not (words(CITATION.sub("", reason)) & words(e.quote)) for e in cited):
            issues.append("citation_reason_no_specific_overlap")
        if request.dimension.value == "demand_pain" and (target.score or 0) >= 4 and count < 3:
            issues.append("demand_anchor_source_shortfall")
        if (
            request.dimension.value == "risk"
            and re.search(
                r"no (?:significant |major |obvious )?(?:legal|risk|privacy|safety)"
                r".{0,45}(?:issues?|concerns?|blockers?)",
                reason,
            )
            and not re.search(r"offline|local.only|no account|no data|data never leaves", evidence)
        ):
            issues.append("unsupported_safety_assurance")
    return issues


def human_reviews(
    root: Path, pool: dict[str, TrainingExample]
) -> tuple[dict[str, TrainingExample], dict[str, Split]]:
    directory = root / "review"
    snapshot = {
        r["example_id"]: TrainingExample.model_validate(r)
        for r in read_rows(directory / "split.jsonl")
    }
    reviewed: dict[str, TrainingExample] = {}
    pinned: dict[str, Split] = {}
    for reviewer in ("momin", "rafay"):
        log = directory / f"review-{reviewer}.jsonl"
        if not log.exists():
            continue
        rows = [r for r in read_rows(log) if r.get("reviewer") == reviewer]
        independent = {r["example_id"] for r in rows if r["kind"] == "independent"}
        for key, record in {r["example_id"]: r for r in rows if r["kind"] == "decision"}.items():
            orig, shown = pool[key], snapshot[key]
            if (
                key not in independent
                or shown.target != orig.target
                or shown.request != orig.request
            ):
                raise ValueError("Human decision does not match the original reviewed draft")
            if key in reviewed:
                raise ValueError("Overlapping human reviews require reconciliation")
            fields = {
                name: str(record[name]) if record.get(name) is not None else ""
                for name in (
                    "corrected_score",
                    "corrected_confidence",
                    "corrected_reason",
                    "corrected_evidence_ids",
                )
            }
            completed, _ = apply_review(
                [orig],
                [
                    fields
                    | {
                        "example_id": key,
                        "reviewer": reviewer,
                        "decision": record["decision"],
                        "note": record.get("note") or "",
                        "corrected_abstain": str(record.get("corrected_abstain", "")).lower(),
                    }
                ],
                datetime.fromisoformat(record["at"]),
            )
            reviewed[key] = completed[0]
            if completed[0].usable:
                pinned[orig.idea_id] = shown.split if shown.split in ("dev", "test") else "test"
    return reviewed, pinned


def protections(root: Path) -> tuple[set[str], set[str]]:
    paths = [
        root.parent / "golden" / "golden.json",
        ROOT / "eval/golden/cases.json",
        ROOT / "eval/m10/dev-ideas.json",
        ROOT / "eval/m10/probe-ideas.json",
    ]
    ids: set[str] = set()
    texts: set[str] = set()
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        new_ids, new_texts = protected_ideas(data)
        ids.update(new_ids)
        texts.update(new_texts)
        for case in data.get("cases", []):
            if "idea_text" in case:
                ids.add(case["case_id"])
                texts.add(case["idea_text"])
                texts.update(case.get("variants", []))
    if not ids or not texts:
        raise ValueError("No protected ideas loaded")
    return ids, texts


def signature(e: TrainingExample) -> str:
    request = e.request.model_dump(mode="json", exclude={"run_id", "allow_fallback"})
    request["idea_text"] = fingerprint(e.request.idea_text)
    request["profile"].pop("user_id", None)
    request["profile"].pop("version", None)
    return json.dumps(request, sort_keys=True, ensure_ascii=False)


def grouped_splits(rows: list[TrainingExample], pinned: dict[str, Split]) -> list[TrainingExample]:
    """Keep IDs and lexical variants together. Reserve six-dimensional dev and test splits."""
    groups: list[list[TrainingExample]] = []
    for row in rows:
        matches = [
            g
            for g in groups
            if any(
                row.idea_id == e.idea_id
                or similarity(row.request.idea_text, e.request.idea_text) >= 0.5
                for e in g
            )
        ]
        if not matches:
            groups.append([row])
        else:
            matches[0].append(row)
            for group in matches[1:]:
                matches[0].extend(group)
                groups.remove(group)
    placement: dict[int, Split] = {}
    for idx, group in enumerate(groups):
        hold = {pinned[e.idea_id] for e in group if e.idea_id in pinned}
        if hold:
            placement[idx] = "test" if "test" in hold else "dev"
    dimensions = {e.request.dimension for e in rows}
    for side in ("test", "dev"):
        assigned = [e for i, group in enumerate(groups) if placement.get(i) == side for e in group]
        need = dimensions - {e.request.dimension for e in assigned}
        size = len(assigned)
        while need or size < 0.12 * len(rows):
            index = min(
                (i for i in range(len(groups)) if i not in placement),
                key=lambda i: (
                    -len(need & {e.request.dimension for e in groups[i]}),
                    abs(len(groups[i]) - 5),
                    hashlib.sha256((side + groups[i][0].idea_id).encode()).hexdigest(),
                ),
            )
            placement[index] = side
            need -= {e.request.dimension for e in groups[index]}
            size += len(groups[index])
    return [
        e.model_copy(update={"split": placement.get(i, "train")})
        for i, g in enumerate(groups)
        for e in g
    ]


def counts(rows: list[TrainingExample]) -> dict[str, int]:
    grounded = [e for e in rows if e.target.evidence_ids and not e.target.abstain]
    return {
        "usable": len(rows),
        "kb_requests": sum(bool(e.request.evidence) for e in rows),
        "kb_cited_scored_after_triage": len(grounded),
        "kb_scored_with_codex_or_human_review": sum(e.origin != "teacher_draft" for e in grounded),
        "abstentions": sum(e.target.abstain for e in rows),
        "profile_based": sum(e.target.basis == "profile" for e in rows),
        "supplementary_without_kb": sum(not e.request.evidence for e in rows),
        "human_checked": sum(e.human_check is not None for e in rows),
        "ai_relabelled": sum(e.ai_review is not None for e in rows),
    }


def run(root: Path, out: Path, rules: LabelRules) -> None:
    raw = load_pool(root)
    human, pinned = human_reviews(root, {e.example_id: e for _, e in raw})
    ids, texts = protections(root)
    prints = {fingerprint(t) for t in texts}
    accepted: dict[str, TrainingExample] = {}
    audit: dict[str, dict[str, Any]] = {}
    corrections = []
    now = datetime.now(UTC)
    for store, original in raw:
        issues = screening(original)
        example = human.get(original.example_id, original)
        decision = "retained_teacher_after_triage"
        if original.example_id in human:
            decision = "human_checked" if example.usable else "human_rejected"
        elif store == "teacher-allam" and "excluded_harmful_scope" not in issues:
            proposal = allam_replacement(original, rules)
            if proposal is None:
                decision = "quarantined"
            elif teacher_problems(proposal, example.request, example.prompt_version):
                decision = "quarantined"
                issues.append("replacement_failed_validation")
            else:
                example = TrainingExample.model_validate(
                    example.model_dump()
                    | {
                        "origin": "ai_reviewed",
                        "target": proposal.model_dump(),
                        "ai_review": AiReview(
                            reviewer="codex", reviewed_at=now, method="batch5b-recovery@v1"
                        ),
                    }
                )
                corrections.append(example)
                decision = "codex_relabelled"
        elif issues:
            decision = "quarantined"
        idea = original.request.idea_text
        if (
            original.idea_id in ids
            or fingerprint(idea) in prints
            or any(similarity(idea, t) >= 0.5 for t in texts)
        ):
            decision = "excluded_protected"
        if decision in {"retained_teacher_after_triage", "codex_relabelled", "human_checked"}:
            key = signature(example)
            prior = accepted.get(key)
            if prior is None or (example.human_check and prior.human_check is None):
                accepted[key] = example
                if prior is not None:
                    audit[prior.example_id]["disposition"] = "deduplicated"
            else:
                decision = "deduplicated"
        audit[original.example_id] = {
            "example_id": original.example_id,
            "store": store,
            "dimension": original.request.dimension.value,
            "kb_request": bool(original.request.evidence),
            "flags": issues,
            "disposition": decision,
        }
    selected = grouped_splits(list(accepted.values()), pinned)
    if leakage(selected, ids, texts) or any(e.prompt_version != "m10-prompt@v3" for e in selected):
        raise ValueError("Protected-idea check or consistent v3 prompt check failed")
    out.mkdir(parents=True, exist_ok=False)
    (out / "audit.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in audit.values()), encoding="utf-8"
    )
    (out / "codex-replacements.jsonl").write_text(dump(corrections), encoding="utf-8")
    (out / "candidate.jsonl").write_text(dump(selected), encoding="utf-8")
    for side in ("train", "dev", "test"):
        records = export(
            selected, side, {"teacher_draft", "human_checked", "human_written", "ai_reviewed"}
        )
        (out / f"{side}.chat.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
        )
    clean = {"protected_texts": len(texts), "leaks": {"candidate.jsonl": []}}
    (out / "verify-clean.json").write_text(json.dumps(clean, indent=2), encoding="utf-8")
    cov = coverage(selected)
    report = {
        "audited": len(raw),
        "initial_kb_requests": sum(bool(e.request.evidence) for _, e in raw),
        "copied_prompt_rows": sum("copied_prompt_example" in r["flags"] for r in audit.values()),
        "dispositions": dict(Counter(r["disposition"] for r in audit.values())),
        "by_store": {
            label: dict(Counter(r["disposition"] for r in audit.values() if r["store"] == label))
            for label in STORES
        },
        "human_decisions": len(human),
        "candidate": counts(selected),
        "by_split": {
            side: counts([e for e in selected if e.split == side])
            for side in ("train", "dev", "test")
        },
        "by_dimension": cov["by_dimension"],
        "score_bands_by_dimension": cov["score_bands_by_dimension"],
        "original_teacher_models": dict(Counter(e.teacher.model for e in selected if e.teacher)),
        "note": (
            "Screened teacher drafts are not independently certified. "
            "Automated lexical screening can miss semantic errors."
        ),
    }
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rules", type=Path, required=True)
    args = parser.parse_args()
    rules = LabelRules.model_validate_json(outside_repo(args.rules).read_text(encoding="utf-8"))
    run(outside_repo(args.root), outside_repo(args.out), rules)


if __name__ == "__main__":
    main()
