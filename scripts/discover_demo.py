"""Native demo of the Discover front half: M7 niches and gaps, then an M8 debate. No Docker.

    python -m scripts.discover_demo --snapshot E:/ideaxis-artifacts/data/snapshot [--niche ID]

It reads the M6 snapshot directly (the same bytes M6 loads), so evidence ids are real. Only
counts and ids are printed; no card text is written anywhere. In the deployed system M3 calls
M7 ``/internal/analyze``, fetches evidence for the gap ids from M6, then calls M8
``/internal/ideate`` with the same two payloads built here.
"""

import argparse
import asyncio
import gzip
import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import HttpUrl

from services.analyst.analyzer import analyze_cards
from services.analyst.cards import SnapshotCardSource
from services.ideation.debate import run_debate
from services.ideation.rules import RuleRoles
from shared.schemas.ideas import Compute, EvidenceItem, Goal, StudentProfile
from shared.schemas.ideation import IdeationRequest


def evidence_for(snapshot: Path, wanted: set[str]) -> list[EvidenceItem]:
    """Evidence items for chunk ids, read from the snapshot (M6 does this over HTTP)."""
    found: list[EvidenceItem] = []
    with gzip.open(snapshot / "cards.jsonl.gz", "rt", encoding="utf-8") as handle:
        for line in handle:
            entry = json.loads(line)
            for chunk in entry["chunks"]:
                if chunk["id"] in wanted:
                    card = entry["card"]
                    found.append(
                        EvidenceItem(
                            evidence_id=chunk["id"],
                            card_id=card["id"],
                            quote=chunk["text"][:600],
                            source=card["primary_source"],
                            url=HttpUrl(card["primary_url"]),
                            retrieved_at=datetime.fromisoformat(card["last_fetched"]).astimezone(
                                UTC
                            ),
                            independent_source_id=f"{card['primary_source']}:{card['id']}",
                        )  # fmt: skip
                    )
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--niche", default=None, help="niche id; default is the top-ranked")
    args = parser.parse_args()
    source = SnapshotCardSource(args.snapshot)
    analysis = analyze_cards(list(source.cards()), source.snapshot_id)
    niche = next((n for n in analysis.niches if args.niche in (None, n.niche_id)), None)
    if niche is None:
        raise SystemExit("unknown niche")
    gaps = [g for g in analysis.gaps if g.niche_id == niche.niche_id]
    print(f"M7: {len(analysis.niches)} niches, niche {niche.niche_id} ({niche.trend}), "
          f"{len(gaps)} gaps")  # fmt: skip
    wanted = {e for g in gaps for e in g.evidence_ids} | set(niche.representative_evidence)
    evidence = evidence_for(args.snapshot, wanted)
    request = IdeationRequest(
        run_id="demo",
        profile=StudentProfile(
            user_id="demo", skills=["python", "react"], hours_per_week=10, weeks_available=10,
            team_size=2, compute=Compute.LAPTOP, goal=Goal.COURSE_PROJECT, interests=["tools"],
        ),
        gaps=gaps, evidence=evidence, trends={niche.niche_id: niche.trend},
    )  # fmt: skip
    result = asyncio.run(run_debate(request, RuleRoles()))
    print(f"M8 ({result.mode}, {result.model_calls} model calls): {result.rounds_run} rounds, "
          f"{len(result.survivors)} survived, {len(result.dropped)} dropped, "
          f"{result.discarded_outputs} discarded")  # fmt: skip
    for outcome in result.survivors + result.dropped:
        idea = outcome.idea
        print(
            f"  {outcome.status:8} {idea.idea_id} gaps={idea.gap_ids} evidence={idea.evidence_ids}"
        )
        print(f"           open objections: {outcome.open_objection_ids}")


if __name__ == "__main__":
    main()
