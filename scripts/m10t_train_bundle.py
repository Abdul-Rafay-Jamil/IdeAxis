"""Bundles for the fine-tuning notebook and for the like-for-like evaluation (private files).

``train`` packs the exported train and validation chat files with the SFT core into one zip for
``jobs/m10/kaggle_m10_finetune.ipynb``. It refuses to run unless the protected-idea check passed
on the same examples. ``eval`` builds a benchmark bundle from human-checked examples so that
the base model, the fine-tuned model (adapter) and the hosted teacher are all scored on the very
same requests with the same prompt and the same human references.

Both bundles hold third-party evidence excerpts: write them outside Git and upload them to
Kaggle as PRIVATE datasets only.

    python -m scripts.m10t_train_bundle train --train train.chat.jsonl --dev dev.chat.jsonl \
        --clean-report verify-clean.json --out E:/ideaxis-artifacts/m10t/bundles
    python -m scripts.m10t_train_bundle eval examples.jsonl --split test \
        --out E:/ideaxis-artifacts/m10t/bundles
"""

import argparse
import hashlib
import json
import subprocess
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.m10_benchmark_report import request_key
from scripts.m10_kaggle_bundle import SOURCE_FILES, write_bundle
from scripts.m10t_dataset import ROOT, load, outside_repo
from shared.schemas.training import TrainingExample

TRAIN_SOURCE = [*SOURCE_FILES, "scripts/m10t_sft.py"]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _commit() -> tuple[str, bool]:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()

    return git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))


def train_manifest(
    train: str, dev: str, clean: dict[str, Any], prompt_version: str
) -> dict[str, Any]:
    leaks = clean.get("leaks", {})
    if not leaks or any(leaks.values()):
        raise ValueError("the protected-idea check must pass (zero leaks) before training")
    rows = [json.loads(x) for x in train.splitlines() if x.strip()]
    if not rows:
        raise ValueError("the training file is empty")
    commit, dirty = _commit()
    return {
        "built_at": datetime.now(UTC).isoformat(),
        "git_commit": commit,
        "working_tree_dirty": dirty,
        "prompt_version": prompt_version,
        "train_records": len(rows),
        "dev_records": sum(1 for x in dev.splitlines() if x.strip()),
        "train_sha256": _sha(train),
        "dev_sha256": _sha(dev),
        "protected_idea_check": {"leaks": 0, "protected_texts": clean.get("protected_texts")},
        "note": "Private: contains third-party excerpts. Teacher drafts are AI judgments.",
    }


def write_train_bundle(
    manifest: dict[str, Any], train: str, dev: str, out: Path, name: str
) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for shared in sorted((ROOT / "shared").rglob("*.py")):
            archive.write(shared, shared.relative_to(ROOT).as_posix())
        for source in TRAIN_SOURCE:
            archive.write(ROOT / source, source)
        archive.writestr("data/train.chat.jsonl", train)
        archive.writestr("data/dev.chat.jsonl", dev)
        archive.writestr("data/manifest.json", json.dumps(manifest, indent=2))
    return path


def eval_rows(examples: Sequence[TrainingExample], split: str) -> list[dict[str, object]]:
    """Benchmark rows for the human-checked examples of one split, each with its reference."""
    rows: list[dict[str, object]] = []
    for e in examples:
        if e.split != split or e.origin == "teacher_draft" or e.human_check is None:
            continue
        rows.append(
            {
                "probe": e.idea_id,
                "request_key": request_key(e.request),
                "request": e.request.model_dump(mode="json"),
                "target": {
                    "abstain": e.target.abstain, "score": e.target.score,
                    "blind": False, "reviewers": [e.human_check.reviewer],
                    "grade": "human_checked_from_teacher_draft",
                },
            }
        )  # fmt: skip
    return rows


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("train")
    p.add_argument("--train", type=Path, required=True)
    p.add_argument("--dev", type=Path, required=True)
    p.add_argument(
        "--clean-report", type=Path, required=True, help="output of m10t_dataset verify-clean"
    )
    p.add_argument("--prompt-version", default="m10-prompt@v3")
    p.add_argument("--name", default="ideaxis-m10-train-bundle")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("eval")
    p.add_argument("examples", type=Path)
    p.add_argument("--split", default="test", choices=["dev", "test"])
    p.add_argument("--prompt-version", default="m10-prompt@v3")
    p.add_argument("--name", default="ideaxis-m10-eval-bundle")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    out = outside_repo(args.out)
    if args.command == "train":
        train = args.train.read_text(encoding="utf-8")
        dev = args.dev.read_text(encoding="utf-8")
        clean = json.loads(args.clean_report.read_text(encoding="utf-8"))
        manifest = train_manifest(train, dev, clean, args.prompt_version)
        print(json.dumps(manifest, indent=2))
        print("bundle:", write_train_bundle(manifest, train, dev, out, args.name))
        return
    rows = eval_rows(load(args.examples), args.split)
    if not rows:
        raise SystemExit("No human-checked examples in that split: review the drafts first.")
    manifest = {
        "built_at": datetime.now(UTC).isoformat(), "requests": len(rows),
        "labelled_requests": len(rows), "prompt_version": args.prompt_version,
        "reference_grade": "human_checked_from_teacher_draft",
        "note": f"{len(rows)} human-checked {args.split} examples. Private: third-party excerpts.",
    }  # fmt: skip
    print("bundle:", write_bundle(rows, manifest, out, args.name))


if __name__ == "__main__":
    main()
