"""The Kaggle notebook must not silently pick one of several attached bundles."""

import glob
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

NOTEBOOK = Path(__file__).resolve().parents[1] / "jobs/m10/kaggle_m10_benchmark.ipynb"


def loader(work: Path) -> dict[str, Any]:
    """Run the notebook's bundle-discovery definitions (the cell up to the search roots)."""
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    source = next("".join(c["source"]) for c in cells if "def discover(" in "".join(c["source"]))
    definitions = source[: source.index("SEARCH_ROOTS =")]
    namespace: dict[str, Any] = {
        "Path": Path, "glob": glob, "hashlib": hashlib, "json": json, "zipfile": zipfile,
        "WORK": work,
    }  # fmt: skip
    exec(definitions, namespace)  # noqa: S102 - the repository's own notebook code
    return namespace


def write_bundle(base: Path, requests: str, *, report: bool = True, labelled: int = 47) -> Path:
    (base / "data").mkdir(parents=True)
    (base / "shared").mkdir()
    (base / "shared/__init__.py").write_text("", encoding="utf-8")
    (base / "data/requests.jsonl").write_bytes(requests.encode())
    manifest = {
        "labelled_requests": labelled,
        "git_commit": "abcdef123456",
        "built_at": "2026-12-04",
    }
    (base / "data/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if report:
        (base / "scripts").mkdir()
        (base / "scripts/m10_benchmark_report.py").write_text("# metrics\n", encoding="utf-8")
    return base


def test_an_outdated_bundle_next_to_a_valid_one_is_listed_and_not_chosen(tmp_path: Path) -> None:
    ns = loader(tmp_path / "work")
    write_bundle(tmp_path / "old", '{"a": 1}\n', report=False, labelled=0)
    write_bundle(tmp_path / "new", '{"b": 2}\n')
    found = ns["discover"]([tmp_path])
    assert len(found) == 2 and sorted(b["usable"] for b in found) == [False, True]
    chosen = ns["choose"](found)
    assert chosen["labelled"] == 47 and chosen["has_report_module"]


def test_two_usable_bundles_stop_the_run_until_one_is_named(tmp_path: Path) -> None:
    ns = loader(tmp_path / "work")
    write_bundle(tmp_path / "one", '{"a": 1}\n')
    write_bundle(tmp_path / "two", '{"b": 2}\n')
    found = ns["discover"]([tmp_path])
    with pytest.raises(RuntimeError, match="refusing to guess"):
        ns["choose"](found)
    sha = hashlib.sha256(b'{"b": 2}\n').hexdigest()[:12]
    assert ns["choose"](found, sha[:6])["sha"] == sha
    with pytest.raises(RuntimeError, match="not exactly one"):
        ns["choose"](found, "ffffff")


def test_only_unusable_bundles_fail_clearly_and_an_empty_search_fails(tmp_path: Path) -> None:
    ns = loader(tmp_path / "work")
    with pytest.raises(FileNotFoundError):
        ns["choose"](ns["discover"]([tmp_path]))
    write_bundle(tmp_path / "old", '{"a": 1}\n', report=False)
    with pytest.raises(RuntimeError, match="none is usable"):
        ns["choose"](ns["discover"]([tmp_path]))


def test_a_zip_and_its_extracted_folder_count_as_one_bundle(tmp_path: Path) -> None:
    ns = loader(tmp_path / "work")
    folder = write_bundle(tmp_path / "extracted", '{"a": 1}\n')
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for path in folder.rglob("*"):
            if path.is_file():
                z.write(path, path.relative_to(folder).as_posix())
    found = ns["discover"]([tmp_path])
    assert len(found) == 1 and found[0]["base"] is not None
    only_zip = ns["discover"]([tmp_path / "work"])  # nothing there
    assert only_zip == []
    zipped = tmp_path / "only-zip"
    zipped.mkdir()
    archive.rename(zipped / "bundle.zip")
    (tmp_path / "extracted").rename(tmp_path / "moved-away")
    found = ns["discover"]([zipped])
    assert len(found) == 1 and found[0]["base"] is None and found[0]["usable"]
    extracted = ns["materialise"](found[0])
    assert (extracted / "data/requests.jsonl").exists() and extracted.name == found[0]["sha"]
