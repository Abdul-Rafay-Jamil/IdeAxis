"""Frozen artifacts must not change by accident.

Hashes are taken after normalising line endings (Git may check files out with CRLF). The golden
cases were frozen on 2026-12-05 (private manifest hash c2295bd0ee70 of the file as written on
Windows); the v2 benchmark artifacts are the 2026-12-04 results. Changing any of them is a new
freeze or a new experiment and must update this list on purpose, in its own commit.
"""

import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PINNED = {
    "eval/golden/cases.json": "4d59a6a28ee8abef",
    "evidence/m10/results-20261204T154626Z.json": "963ded9d7bd588b6",
    "evidence/m10/results-20261204T194444Z.json": "8f91e536031e2e8d",
    "evidence/m10/benchmark-20261204T154626Z-analysis.json": "227c9ad8577d33af",
    "evidence/m10/benchmark-20261204T194444Z-compare.json": "798cf9f61fbe233e",
    "eval/m10/dev-labels.json": "afbe356e33761ac1",
}


@pytest.mark.parametrize("name", sorted(PINNED))
def test_frozen_artifact_is_unchanged(name: str) -> None:
    data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest()[:16] == PINNED[name], f"{name} changed"


def test_prompt_v2_results_say_they_are_v2() -> None:
    for name in PINNED:
        if name.startswith("evidence/m10/results-"):
            assert '"prompt_version": "m10-prompt@v2"' in (ROOT / name).read_text(encoding="utf-8")
