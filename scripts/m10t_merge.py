"""Merge accepted drafts from several teacher stores into one example file.

Each teacher keeps its own checkpoint store (``--store`` of ``m10t_teacher run``), so no model
ever overwrites another's records. This tool reads the stores in priority order and keeps
**exactly one** accepted draft per request: the first store that has one. A later teacher's draft
of the same request is counted and dropped, never added as a second training row, so no request
appears twice and the idea-level split stays valid. Every row keeps its teacher model and time.

    python -m scripts.m10t_merge --requests permitted.jsonl --requests evidence.jsonl \
        --store groq-gpt-oss-20b=E:/ideaxis-artifacts/m10t/teacher \
        --store groq-other=E:/ideaxis-artifacts/m10t/teacher-other \
        --out E:/ideaxis-artifacts/m10t/examples-merged.jsonl

Then run ``m10t_dataset split`` and ``verify-clean`` on the merged file. Output stays outside Git.
"""

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scripts.m10t_dataset import outside_repo
from scripts.m10t_teacher import Item, Store, assemble, load_items
from shared.schemas.training import TrainingExample


def merge_stores(
    items: Sequence[Item], stores: Sequence[tuple[str, Store]]
) -> tuple[list[TrainingExample], dict[str, Any]]:
    """One example per request, from the first store (in the order given) that accepted it."""
    unique = list({i.request_key: i for i in items}.values())
    kept: dict[str, str] = {}
    examples: list[TrainingExample] = []
    dropped: Counter[str] = Counter()
    for provider, store in stores:
        for example in assemble(unique, store, provider):
            if example.example_id in kept:
                dropped[provider] += 1
                continue
            kept[example.example_id] = provider
            examples.append(example)
    models = Counter(e.teacher.model for e in examples if e.teacher)
    summary = {
        "requests": len(unique),
        "examples": len(examples),
        "requests_without_a_draft": len(unique) - len(examples),
        "by_store": dict(Counter(kept.values())),
        "by_teacher_model": dict(models),
        "later_duplicates_dropped": dict(dropped),
        "ideas": len({e.idea_id for e in examples}),
    }
    return examples, summary


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=Path, action="append", required=True)
    parser.add_argument(
        "--store", action="append", required=True, metavar="LABEL=DIR",
        help="a teacher store, highest priority first",
    )  # fmt: skip
    parser.add_argument("--out", type=Path, required=True, help="outside the repository")
    args = parser.parse_args(argv)
    stores = []
    for spec in args.store:
        label, _, directory = spec.partition("=")
        if not label or not directory:
            raise SystemExit(f"--store needs LABEL=DIR, got {spec!r}")
        if not Path(directory).is_dir():
            raise SystemExit(f"store not found: {directory}")
        stores.append((label, Store(Path(directory))))
    out = outside_repo(args.out)
    items = [i for path in args.requests for i in load_items(path)]
    examples, summary = merge_stores(items, stores)
    out.write_text("".join(e.model_dump_json() + "\n" for e in examples), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
