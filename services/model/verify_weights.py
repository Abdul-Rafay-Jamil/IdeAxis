"""Verify a provisioned GGUF file against the pinned manifest before the runtime loads it.

    python -m services.model.verify_weights --models-dir /models --model-id <id>

Run as the M10 pod's init container. Weights are provisioned privately (never in Git or an
image); a missing or altered file stops the pod instead of serving an unknown model.
"""

import argparse
import hashlib
import sys
from pathlib import Path

from services.model.settings import MANIFEST, load_manifest_entry


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify(models_dir: Path, model_id: str, manifest: Path = MANIFEST) -> str | None:
    """Return None when the file matches, else a short reason."""
    entry = load_manifest_entry(manifest, model_id)
    path = models_dir / entry["artifact"]
    if not path.is_file():
        return f"missing {path}"
    if path.stat().st_size != entry["bytes"]:
        return f"size mismatch for {path.name}"
    if sha256_file(path) != entry["sha256"]:
        return f"checksum mismatch for {path.name}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models-dir", type=Path, default=Path("/models"))
    parser.add_argument("--model-id", required=True)
    args = parser.parse_args()
    problem = verify(args.models_dir, args.model_id)
    if problem:
        print(f"weights NOT verified: {problem}", file=sys.stderr)
        return 1
    print(f"weights verified: {args.model_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
