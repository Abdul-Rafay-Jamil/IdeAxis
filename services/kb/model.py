"""Pinned identity of the embedding model shared by ingestion (M6i) and retrieval (M6)."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


class ModelIntegrityError(Exception):
    """The provisioned model files are missing or differ from the pinned manifest."""


@dataclass(frozen=True)
class ModelManifest:
    name: str
    repository: str
    revision: str
    dimension: int
    license: str
    query_prefix: str
    files: dict[str, str]  # file name -> SHA-256

    @property
    def version(self) -> str:
        """The tag stored with every vector. Vectors with another tag are never compared.

        "/" is not allowed in a VersionTag, so "BAAI/bge-base-en-v1.5" becomes "BAAI:bge-...".
        """
        return f"{self.name.replace('/', ':')}@{self.revision[:12]}"


def load_manifest(path: Path | None = None) -> ModelManifest:
    path = path or Path(__file__).with_name("model_manifest.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    return ModelManifest(**data)


MANIFEST = load_manifest()


def model_dir(root: Path) -> Path:
    return root / MANIFEST.repository.replace("/", "__") / MANIFEST.revision


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_model_dir(directory: Path, manifest: ModelManifest = MANIFEST) -> int:
    """Check every pinned file's checksum and return the total size in bytes."""
    total = 0
    for name, expected in manifest.files.items():
        path = directory / name
        if not path.is_file():
            raise ModelIntegrityError(f"missing {name}")
        if sha256(path) != expected:
            raise ModelIntegrityError(f"checksum mismatch for {name}")
        total += path.stat().st_size
    return total
