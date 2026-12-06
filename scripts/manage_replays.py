"""M2 operator maintenance. Keep private bundles in a protected directory outside the clone."""

import argparse
import os
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from services.profile.db import create_db_engine, create_session_factory
from services.profile.replays import purge_replays
from services.profile.repositories import SqlRunRepository, utc_now

ROOT = Path(__file__).resolve().parents[1]


def export_file(destination: Path, payload: str) -> None:
    path = destination.resolve()
    if (
        not path.name.endswith(".replay.json")
        or path.is_relative_to(ROOT)
        or any((parent / ".git").exists() for parent in path.parents)
    ):
        raise ValueError("use protected storage outside the checkout")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    purge = modes.add_parser("purge")
    purge.add_argument("--limit", type=int, default=200)
    export = modes.add_parser("export")
    export.add_argument("--owner", required=True)
    export.add_argument("--run", required=True)
    export.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        engine = create_db_engine(os.environ["IDEAXIS_PROFILE_DATABASE_URL"])
        try:
            sessions = create_session_factory(engine)
            if args.mode == "purge":
                with sessions.begin() as session:
                    cleared = purge_replays(session, utc_now(), args.limit)
                print(f'{{"expired_payloads_cleared": {cleared}}}')
            else:
                payload = SqlRunRepository(sessions).export_replay(args.owner, args.run)
                if payload is None:
                    raise ValueError("replay unavailable")
                export_file(args.output, payload)
        finally:
            engine.dispose()
    except (KeyError, OSError, SQLAlchemyError, ValueError):
        parser.exit(2, "Replay maintenance failed. Check authorization, retention and storage.\n")


if __name__ == "__main__":
    main()
