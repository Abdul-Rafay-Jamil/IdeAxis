"""Scout command line, used by the Kubernetes CronJobs and for provisioning collection.

Scheduled (deployed): requests go to M5 over the internal network and records go to M6.

    python -m services.scouts.collect --source hackernews --max-records 300

Provisioning (developer machine, one-off): the M5 fetcher runs in-process with the same
allow-list, robots, rate-limit and sanitiser code, and records are appended to a JSONL file.

    python -m services.scouts.collect --source all --direct --out E:/ideaxis-artifacts/data/raw
"""

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx2

from services.scouts.adapters import Cursor, build_scout
from services.scouts.runner import (
    HttpKbSink,
    HttpToolClient,
    InProcessToolClient,
    JsonlSink,
    RecordSink,
    ToolClient,
    report_json,
    run_scout,
)
from shared.internal import HEADER
from shared.schemas.kb import SOURCES, Source


async def latest_published(kb: httpx2.AsyncClient, token: str, source: Source) -> datetime | None:
    """Incremental cursor: the newest publication M6 already holds for this source."""
    response = await kb.get(f"/internal/sources/{source}/latest", headers={HEADER: token})
    response.raise_for_status()
    value = response.json().get("newest_published_at")
    return datetime.fromisoformat(value) if value else None


async def main_async(args: argparse.Namespace) -> int:
    sources: list[Source] = list(SOURCES) if args.source == "all" else [args.source]
    token = os.environ.get("IDEAXIS_SCOUTS_INTERNAL_TOKEN", "")
    closers: list[httpx2.AsyncClient] = []
    tools: ToolClient
    sink: RecordSink
    kb: httpx2.AsyncClient | None = None
    if args.direct:
        from services.tools.fetcher import Fetcher
        from services.tools.main import USER_AGENT

        raw = httpx2.AsyncClient(trust_env=False)
        closers.append(raw)
        tools = InProcessToolClient(Fetcher(raw, user_agent=USER_AGENT).fetch)
        if args.out is None:
            print("--direct requires --out", file=sys.stderr)
            return 2
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    else:
        tools_http = httpx2.AsyncClient(
            base_url=os.environ.get("IDEAXIS_SCOUTS_TOOLS_URL", "http://tools:8000"),
            timeout=60,
        )
        kb = httpx2.AsyncClient(
            base_url=os.environ.get("IDEAXIS_SCOUTS_KB_URL", "http://kb:8000"), timeout=600
        )
        closers += [tools_http, kb]
        tools = HttpToolClient(tools_http, token)
    status = 0
    try:
        for source in sources:
            cursor = Cursor()
            if args.direct:
                sink = JsonlSink(Path(args.out) / f"{source}-{stamp}.jsonl")
            else:
                assert kb is not None
                sink = HttpKbSink(kb, token)
                if args.incremental:
                    cursor.since = await latest_published(kb, token, source)
            report = await run_scout(
                build_scout(source), tools, sink, cursor=cursor, max_records=args.max_records
            )
            print(report_json(report))
            if report.normalized == 0 and report.errors:
                status = 1
    finally:
        for client in closers:
            await client.aclose()
    return status


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=[*SOURCES, "all"], required=True)
    parser.add_argument("--max-records", type=int, default=300)
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--incremental", action=argparse.BooleanOptionalAction, default=True)
    raise SystemExit(asyncio.run(main_async(parser.parse_args())))


if __name__ == "__main__":
    main()
