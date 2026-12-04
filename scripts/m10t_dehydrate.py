"""Dehydrated training data (decision D8): evidence references in Git, quotes only in private.

A training request holds third-party evidence excerpts. This module stores each request without
them: every evidence item keeps its id, its platform and the SHA-256 of the exact quote the
model saw, and the rubric is replaced by its version. A dehydrated file therefore contains only
what the project may publish (our own ideas, profiles, computed features, ids, targets and
provenance). **Rehydration** rebuilds the exact request from the local knowledge base snapshot
or from a private evidence store, and fails loudly on a missing id, a changed quote or a
changed rubric, so an incomplete example can never be produced silently.

    python -m scripts.m10t_dehydrate dehydrate requests.jsonl \
        --out eval/m10t/requests.dehydrated.jsonl
    python -m scripts.m10t_dehydrate rehydrate eval/m10t/requests.dehydrated.jsonl \
        --out E:/ideaxis-artifacts/m10t/requests.rehydrated.jsonl
    python -m scripts.m10t_dehydrate verify eval/m10t/requests.dehydrated.jsonl

Raw teacher responses, full evidence and training files never go to Git. ``dehydrate`` is the
only tool that writes into the repository, and it refuses to write any quote.
"""

import argparse
import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from scripts.m10_benchmark_report import request_key
from scripts.m10t_dataset import ROOT
from scripts.m10t_requests import POISON
from services.scorers.rubrics import load_rubrics
from services.scorers.settings import RUBRICS
from shared.schemas.inference import ModelScoreRequest
from shared.schemas.training import TrainingExample

SCHEMA = "ideaxis.m10t.dehydrated/1"
INJECTION_ID = "card_poison#c0"  # the synthetic injected item: rebuilt from a constant
SHINGLE_WORDS = 8  # this many consecutive words copied from evidence count as a quote
QUOTE_KEYS = {"quote", "text", "excerpt"}
_PRIVATE = re.compile(
    r"(?:[A-Za-z]:[\\/]+ideaxis-artifacts|gsk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{16,})"
)


class RehydrationError(Exception):
    """The request cannot be rebuilt exactly. Never swallow this."""


class MissingEvidence(RehydrationError):
    pass


class EvidenceChanged(RehydrationError):
    pass


class EvidenceSource(Protocol):
    def lookup(self, evidence_ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        """Evidence id to (platform, quote exactly as the model saw it) for the ids found."""
        ...


class JsonEvidenceSource:
    """A private evidence store: ``{"<id>": {"source": "...", "quote": "..."}}``."""

    def __init__(self, path: Path) -> None:
        self._data: dict[str, dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))

    def lookup(self, evidence_ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        return {
            i: (self._data[i]["source"], self._data[i]["quote"])
            for i in evidence_ids
            if i in self._data
        }


class KbEvidenceSource:
    """The local knowledge base snapshot, cut exactly as retrieval and M9 cut it."""

    def __init__(self, store: Any, quote_chars: int = 600) -> None:
        from services.kb.retrieval import QUOTE_CHARS

        self._store, self._quote_chars, self._limit = store, quote_chars, QUOTE_CHARS

    def lookup(self, evidence_ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        found: dict[str, tuple[str, str]] = {}
        for view in self._store.chunks(list(evidence_ids)):
            quote = view.chunk.text
            if len(quote) > self._limit:  # services/kb/retrieval.py: to_hit
                quote = quote[: self._limit - 1].rsplit(" ", 1)[0] + "…"
            found[view.chunk.id] = (view.card.primary_source, quote[: self._quote_chars].strip())
        return found


def quote_hash(quote: str) -> str:
    return hashlib.sha256(quote.strip().encode()).hexdigest()


def dehydrate_request(request: ModelScoreRequest) -> dict[str, Any]:
    data = request.model_dump(mode="json")
    data["rubric"] = {
        "dimension": request.rubric.dimension.value,
        "version": request.rubric.version,
    }
    data["evidence"] = [
        {"evidence_id": e.evidence_id, "source": e.source, "quote_sha256": quote_hash(e.quote)}
        for e in request.evidence
    ]
    return data


def rehydrate_request(
    data: Mapping[str, Any], source: EvidenceSource, rubrics: Any | None = None
) -> ModelScoreRequest:
    rubric_set = rubrics or load_rubrics(RUBRICS)
    refs = list(data["evidence"])
    wanted = [r["evidence_id"] for r in refs if r["evidence_id"] != INJECTION_ID]
    found = source.lookup(wanted)
    missing = sorted(set(wanted) - set(found))
    if missing:
        raise MissingEvidence(
            f"evidence not found: {', '.join(missing[:5])} ({len(missing)} in all)"
        )
    items = []
    for ref in refs:
        eid = ref["evidence_id"]
        platform, quote = ("devto", POISON) if eid == INJECTION_ID else found[eid]
        if quote_hash(quote) != ref["quote_sha256"]:
            raise EvidenceChanged(f"{eid}: the stored quote differs from the one the model saw")
        items.append({"evidence_id": eid, "source": ref.get("source", platform), "quote": quote})
    rubric = rubric_set.rubrics[data["rubric"]["dimension"]]
    if rubric.version != data["rubric"]["version"]:
        raise EvidenceChanged(f"rubric {data['rubric']['version']} is now {rubric.version}")
    return ModelScoreRequest.model_validate(
        {**data, "rubric": rubric.model_dump(mode="json"), "evidence": items}
    )


def _shingles(text: str, n: int = SHINGLE_WORDS) -> set[str]:
    words = re.findall(r"\w+", text.lower())
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def copied_quote(request: ModelScoreRequest, *texts: str | None) -> bool:
    """True when any text repeats a run of evidence words, which would republish the excerpt."""
    evidence: set[str] = set()
    for item in request.evidence:
        if item.evidence_id != INJECTION_ID:
            evidence |= _shingles(item.quote)
    return any(t and _shingles(t) & evidence for t in texts)


def dehydrate_example(example: TrainingExample) -> dict[str, Any]:
    target = example.target
    if copied_quote(
        example.request, target.reason, target.legal_or_safety_blocker, target.duplicate_product
    ):
        raise ValueError(
            f"{example.example_id}: the target repeats {SHINGLE_WORDS}+ words of evidence; "
            "rewrite it before it can be stored in Git"
        )
    data = example.model_dump(mode="json")
    data["request"] = dehydrate_request(example.request)
    return {"schema": SCHEMA, **data}


def rehydrate_example(
    data: Mapping[str, Any], source: EvidenceSource, rubrics: Any | None = None
) -> TrainingExample:
    body = {k: v for k, v in data.items() if k != "schema"}
    request = rehydrate_request(body["request"], source, rubrics)
    return TrainingExample.model_validate({**body, "request": request.model_dump(mode="json")})


def assert_publishable(text: str) -> None:
    """Refuse a dehydrated file that holds a quote field, a private path or a key."""

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in QUOTE_KEYS:
                    raise ValueError(f"a '{key}' field must not be committed")
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for line in text.splitlines():
        if line.strip():
            walk(json.loads(line))
    if _PRIVATE.search(text):
        raise ValueError("a private path or an API key pattern is present")


def dehydrate_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Request rows (``idea_id``, ``request_key``, ``request`` ...) without their quotes."""
    out = []
    for row in rows:
        request = ModelScoreRequest.model_validate(row["request"])
        out.append({"schema": SCHEMA} | {k: v for k, v in row.items() if k != "request"}
                   | {"request": dehydrate_request(request)})  # fmt: skip
    return out


def rehydrate_rows(
    rows: Iterable[Mapping[str, Any]], source: EvidenceSource, rubrics: Any | None = None
) -> list[dict[str, Any]]:
    """Rebuild request rows and check that each reproduces its stored ``request_key``."""
    out = []
    for row in rows:
        body = {k: v for k, v in row.items() if k != "schema"}
        request = rehydrate_request(body["request"], source, rubrics)
        if "request_key" in body and request_key(request) != body["request_key"]:
            raise EvidenceChanged(f"{body['idea_id']}: rebuilt request has another request_key")
        out.append(body | {"request": request.model_dump(mode="json")})
    return out


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _inside_repo(path: Path) -> bool:
    resolved = path.resolve()
    return ROOT in (resolved, *resolved.parents)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("dehydrate")
    p.add_argument("rows", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("rehydrate")
    p.add_argument("rows", type=Path)
    p.add_argument("--out", type=Path, required=True, help="outside the repository")
    p.add_argument("--store", type=Path, help="a private evidence store instead of the KB")
    p = sub.add_parser("verify", help="check that a dehydrated file is safe to publish")
    p.add_argument("rows", type=Path)
    args = parser.parse_args(argv)
    if args.command == "verify":
        assert_publishable(args.rows.read_text(encoding="utf-8"))
        print(f"{len(_load(args.rows))} row(s) hold no quote, private path or key")
        return
    if args.command == "dehydrate":
        text = "".join(
            json.dumps(r, ensure_ascii=False) + "\n" for r in dehydrate_rows(_load(args.rows))
        )
        assert_publishable(text)
        args.out.write_text(text, encoding="utf-8")
        print(f"dehydrated {len(text.splitlines())} row(s) -> {args.out}")
        return
    if _inside_repo(args.out):
        raise SystemExit("Rehydrated data holds third-party excerpts: write it outside Git.")
    if args.store:
        source: EvidenceSource = JsonEvidenceSource(args.store)
    else:
        from services.kb.local import open_knowledge_base

        _, store, _ = open_knowledge_base()
        source = KbEvidenceSource(store)
    try:
        rows = rehydrate_rows(_load(args.rows), source)
    except RehydrationError as exc:
        raise SystemExit(f"Cannot rehydrate: {exc}") from exc
    args.out.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    print(f"rehydrated {len(rows)} row(s) -> {args.out}")


if __name__ == "__main__":
    main()
