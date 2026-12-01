"""Provision the pinned embedding model explicitly, outside any running service.

Runtime services never download models: M5 is the only internet exit. Run this once on a
developer machine or in an image build step, then point ``IDEAXIS_KB_MODEL_DIR`` at the result.

    python -m scripts.provision_model --dest E:/ideaxis-artifacts/models
    python -m scripts.provision_model --dest /models --verify-only

The repository, revision and SHA-256 of every file come from ``services/kb/model_manifest.json``.
A mismatch fails loudly instead of silently loading a different model.
"""

import argparse
import sys
from pathlib import Path

from services.kb.model import MANIFEST, ModelIntegrityError, model_dir, verify_model_dir


def download(dest: Path) -> Path:
    from huggingface_hub import snapshot_download  # provisioning-only dependency

    target = model_dir(dest)
    snapshot_download(
        repo_id=MANIFEST.repository,
        revision=MANIFEST.revision,
        local_dir=target,
        allow_patterns=list(MANIFEST.files),
    )
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args(argv)
    target = model_dir(args.dest) if args.verify_only else download(args.dest)
    try:
        size = verify_model_dir(target)
    except ModelIntegrityError as exc:
        print(f"model verification failed: {exc}", file=sys.stderr)
        return 1
    print(f"{MANIFEST.name}@{MANIFEST.revision[:12]} verified at {target} ({size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
