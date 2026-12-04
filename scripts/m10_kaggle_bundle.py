"""Build the private input bundle for the Kaggle M10 benchmark notebook.

The bundle holds (1) the exact M10 request for every dimension of every probe idea, built by
the real M9 agents from the local knowledge-base snapshot, and (2) the minimal IdeAxis source
the notebook needs to render prompts and run the same deterministic output checks as M10.

The requests contain third-party evidence excerpts, so the bundle is written OUTSIDE the
repository and must be uploaded to Kaggle as a PRIVATE dataset (never public):

    python -m scripts.m10_kaggle_bundle --out E:/ideaxis-artifacts/m10/kaggle
"""

import argparse
import asyncio
import json
import subprocess
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from scripts.m10_smoke import PROBES, ROOT, evidence_for
from services.kb.local import open_knowledge_base
from services.model.providers import FixtureProvider
from services.model.service import Limits, ScoringService
from services.scorers.agents import AGENTS, ScoringAgents
from services.scorers.rubrics import load_rubrics
from services.scorers.settings import RUBRICS
from shared.schemas.ideas import StudentProfile
from shared.schemas.inference import ModelScoreRequest, ModelScoreResponse
from shared.schemas.scoring import ScoringRequest

SOURCE_FILES = [
    "services/__init__.py",
    "services/model/__init__.py",
    "services/model/prompt.py",
    "services/model/models.json",
    "services/tools/__init__.py",
    "services/tools/sanitize.py",
]


class Capture:
    """Records each M10 request. Answers with the labelled TEST FIXTURE, which is discarded."""

    def __init__(self) -> None:
        self.service = ScoringService(FixtureProvider(), Limits())
        self.requests: list[ModelScoreRequest] = []

    async def score(self, request: ModelScoreRequest) -> ModelScoreResponse:
        self.requests.append(request)
        return await self.service.score(request)


async def build_requests(evidence_limit: int) -> list[dict[str, object]]:
    rubrics = load_rubrics(RUBRICS)
    capture = Capture()
    agents = ScoringAgents(rubrics, capture)
    retriever, _, _ = open_knowledge_base()
    rows: list[dict[str, object]] = []
    for probe in PROBES:
        profile = StudentProfile(user_id="probe", **probe["profile"])
        evidence = evidence_for(retriever, probe["text"], evidence_limit, bool(probe.get("poison")))
        for name, spec in AGENTS.items():
            start = len(capture.requests)
            await agents.score(
                ScoringRequest(
                    run_id="kaggle",
                    idea_id=probe["id"],
                    version=1,
                    idea_text=probe["text"],
                    profile=profile,
                    evidence=evidence,
                    agent=name,
                    dimensions=list(spec.dimensions),
                    rubrics_version=rubrics.set_version,
                )  # fmt: skip
            )
            for request in capture.requests[start:]:
                rows.append({"probe": probe["id"], "request": request.model_dump(mode="json")})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=int, default=8)
    parser.add_argument("--out", type=Path, required=True, help="directory outside the repo")
    args = parser.parse_args()
    out = args.out.resolve()
    if ROOT in (out, *out.parents):
        raise SystemExit("The bundle contains third-party excerpts; write it outside the repo.")
    rows = asyncio.run(build_requests(args.evidence))
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    )
    manifest = {
        "built_at": datetime.now(UTC).isoformat(),
        "git_commit": commit,
        "working_tree_dirty": dirty,
        "requests": len(rows),
        "probes": len(PROBES),
        "note": "Probe requests carry no labels. Private: contains third-party excerpts.",
    }
    out.mkdir(parents=True, exist_ok=True)
    bundle = out / "ideaxis-m10-bundle.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted((ROOT / "shared").rglob("*.py")):
            archive.write(path, path.relative_to(ROOT).as_posix())
        for name in SOURCE_FILES:
            archive.write(ROOT / name, name)
        archive.writestr("data/requests.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        archive.writestr("data/manifest.json", json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))
    print(f"bundle: {bundle}")


if __name__ == "__main__":
    main()
