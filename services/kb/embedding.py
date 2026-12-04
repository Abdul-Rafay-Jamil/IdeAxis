"""Replaceable text-embedding port with one real and one clearly labelled fixture implementation."""

import hashlib
import math
import os
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from services.kb.model import MANIFEST, ModelManifest, model_dir, verify_model_dir

Vector = list[float]


class Embedder(Protocol):
    version: str  # stored with every vector; mixing versions is refused
    dimension: int

    def embed_documents(self, texts: Sequence[str]) -> list[Vector]: ...
    def embed_query(self, text: str) -> Vector: ...


class EmbeddingMismatch(Exception):
    """Stored vectors were produced by a different model or dimension."""


class FastEmbedEmbedder:
    """BGE through FastEmbed on CPU with quantized ONNX. Loads only the pinned local files.

    One instance per process. Thread count and batch size are conservative so that the model fits
    the 8 GB development laptop and its 3.75 GiB Docker allowance.
    """

    def __init__(
        self,
        models_root: Path,
        *,
        threads: int = 2,
        batch_size: int = 16,
        manifest: ModelManifest = MANIFEST,
        verify: bool = True,
    ) -> None:
        from fastembed import TextEmbedding  # heavy import kept out of fixture-only processes

        directory = model_dir(models_root)
        if verify:
            verify_model_dir(directory, manifest)
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        self._model = TextEmbedding(
            model_name=manifest.name,
            specific_model_path=str(directory),
            local_files_only=True,
            threads=threads,
            cuda=False,
        )
        self._batch = batch_size
        self._prefix = manifest.query_prefix
        self._lock = threading.Lock()  # ONNX sessions are shared; keep calls serialized
        self.version = manifest.version
        self.dimension = manifest.dimension

    def embed_documents(self, texts: Sequence[str]) -> list[Vector]:
        with self._lock:
            vectors = self._model.embed(list(texts), batch_size=self._batch)
            return [[float(x) for x in vector] for vector in vectors]

    def embed_query(self, text: str) -> Vector:
        with self._lock:
            vector = next(iter(self._model.embed([self._prefix + text], batch_size=1)))
            return [float(x) for x in vector]


_TOKEN = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    """DETERMINISTIC FIXTURE for offline tests only. Not a semantic model.

    It hashes word tokens into a fixed number of buckets, so it only rewards shared words. Results
    produced with it must never be reported as semantic retrieval quality.
    """

    def __init__(self, dimension: int = 64) -> None:
        self.dimension = dimension
        self.version = f"fixture-hashing@{dimension}"

    def _vector(self, text: str) -> Vector:
        vector = [0.0] * self.dimension
        for token in _TOKEN.findall(text.lower()):
            bucket = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big")
            vector[bucket % self.dimension] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]

    def embed_documents(self, texts: Sequence[str]) -> list[Vector]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> Vector:
        return self._vector(text)


def check_compatible(
    stored_version: str | None, stored_dim: int | None, embedder: Embedder
) -> None:
    """Refuse to mix vectors from different models or dimensions in one index."""
    if stored_version is None:
        return
    if stored_version != embedder.version or stored_dim != embedder.dimension:
        raise EmbeddingMismatch(
            f"index holds {stored_version}/{stored_dim}, embedder is "
            f"{embedder.version}/{embedder.dimension}; re-embed or use the pinned model"
        )


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)
