"""Remaining-request pool for the next teacher: a candidate file minus every accepted key.

Offline and read-only on the stores. Candidates keep their order, so a balanced file stays
balanced. Nothing here reaches a provider.

    python -m scripts.m10t_pool CANDIDATES --store DIR [--store DIR ...] --out FILE
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from scripts.m10t_dataset import outside_repo


def accepted_keys(store: Path) -> set[str]:
    path = store / "results.jsonl"
    if not path.exists():
        return set()
    keys: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") == "accepted":
            keys.add(str(row["request_key"]))
    return keys


def remaining(candidates: Path, stores: Sequence[Path]) -> tuple[list[str], int]:
    done: set[str] = set()
    for store in stores:
        done |= accepted_keys(store)
    lines = [x for x in candidates.read_text(encoding="utf-8").splitlines() if x.strip()]
    kept = [x for x in lines if json.loads(x)["request_key"] not in done]
    return kept, len(done)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidates", type=Path)
    parser.add_argument("--store", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    kept, done = remaining(args.candidates, args.store)
    out = outside_repo(args.out)
    out.write_text("".join(x + "\n" for x in kept), encoding="utf-8")
    print(f"{done} accepted keys excluded; {len(kept)} requests -> {out}")


if __name__ == "__main__":
    main()
