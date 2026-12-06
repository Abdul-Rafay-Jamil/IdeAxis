"""Replay a protected or synthetic bundle offline without service clients."""

import argparse
from pathlib import Path

from pydantic import ValidationError

from services.verdict.replay import ReplayError, load_bundle, replay
from shared.schemas.replay import MAX_REPLAY_BYTES, ReplayRules


def bounded_read(path: Path) -> bytes:
    with path.open("rb") as stream:
        return stream.read(MAX_REPLAY_BYTES + 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--candidate", type=Path, help="Versioned ReplayRules JSON")
    args = parser.parse_args()
    try:
        bundle = load_bundle(bounded_read(args.bundle))
        rules = None
        if args.candidate is not None:
            raw = bounded_read(args.candidate)
            if len(raw) > MAX_REPLAY_BYTES:
                raise ReplayError("candidate_size_limit")
            rules = ReplayRules.model_validate_json(raw)
        result = replay(bundle, rules)
    except (OSError, ValidationError, ReplayError):
        parser.exit(2, "Replay rejected: invalid, incompatible, incomplete or expired input.\n")
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
