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


def verify(
    models_dir: Path, model_id: str, manifest: Path = MANIFEST, *, artifact: str | None = None
) -> str | None:
    """Return None when the file matches, else a short reason."""
    entry = load_manifest_entry(manifest, model_id)
    filename = entry["artifact"]
    if not isinstance(filename, str) or Path(filename).name != filename or filename in {"", ".."}:
        return "invalid artifact filename"
    if artifact is not None and filename != artifact:
        return "runtime artifact does not match the pinned model"
    path = models_dir / filename
    if path.is_symlink():
        return "artifact must be a regular file on the private weights mount"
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
    parser.add_argument("--artifact", help="Require the runtime filename to match the manifest")
    args = parser.parse_args()
    problem = verify(args.models_dir, args.model_id, artifact=args.artifact)
    if problem:
        print(f"weights NOT verified: {problem}", file=sys.stderr)
        return 1
    print(f"weights verified: {args.model_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
