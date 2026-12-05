"""Build the private input bundle for the Kaggle M10 benchmark notebook.

The bundle holds (1) the exact M10 request for every dimension of every probe idea, built by
the real M9 agents from the local knowledge-base snapshot, and (2) the minimal IdeAxis source
the notebook needs to render prompts and run the same deterministic output checks as M10.

The requests contain third-party evidence excerpts, so the bundle is written OUTSIDE the
repository and must be uploaded to Kaggle as a PRIVATE dataset (never public):

    python -m scripts.m10_kaggle_bundle --out E:/ideaxis-artifacts/m10/kaggle
    python -m scripts.m10_kaggle_bundle --ideas eval/m10/dev-ideas.json \
        --labels eval/m10/dev-labels.json --name ideaxis-m10-dev-bundle --out E:/...

Every row carries ``request_key`` (a hash of the exact request). ``--labels`` attaches the
reconciled human target of a row only when the labeller saw that same request; a row whose
evidence changed since labelling is left unlabelled and counted in the manifest.
"""

import argparse
import asyncio
import json
import subprocess
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.m10_benchmark_report import request_key
from scripts.m10_smoke import PROBE_FILE, ROOT, evidence_for
from services.kb.local import open_knowledge_base
from services.model.providers import FixtureProvider
from services.model.service import Limits, OutputInvalid, ScoringService, Unavailable
from services.scorers.agents import AGENTS, ScoringAgents
from services.scorers.rubrics import load_rubrics
from services.scorers.settings import RUBRICS
from shared.schemas.ideas import StudentProfile
from shared.schemas.inference import (
    Attempt,
    Extra,
    ModelJudgment,
    ModelScoreRequest,
    ModelScoreResponse,
    Usage,
)
from shared.schemas.scoring import ScoringRequest

SOURCE_FILES = [
    "services/__init__.py",
    "services/model/__init__.py",
    "services/model/prompt.py",
    "services/model/models.json",
    "services/tools/__init__.py",
    "services/tools/sanitize.py",
    # The notebook computes its metrics with the same code as the local re-analysis.
    "scripts/__init__.py",
    "scripts/m10_benchmark_report.py",
]


class Capture:
    """Records each M10 request. Answers with the labelled TEST FIXTURE, which is discarded."""

    def __init__(self, prompt_version: str = "m10-prompt@v2") -> None:
        self.service = ScoringService(FixtureProvider(), Limits(), prompt_version=prompt_version)
        self.prompt_version = prompt_version
        self.requests: list[ModelScoreRequest] = []

    async def score(self, request: ModelScoreRequest) -> ModelScoreResponse:
        self.requests.append(request)
        try:
            return await self.service.score(request)
        except (OutputInvalid, Unavailable):
            # Only the request matters here. The fixture cannot answer a request it was never
            # built for (for example a profile-based feasibility one), so return an abstention.
            hours = 1.0 if Extra.BUILD_HOURS in request.extras else None
            judgment = ModelJudgment(
                abstain=True, reason="capture only", estimated_build_hours=hours
            )
            identity = FixtureProvider().identity
            return ModelScoreResponse(
                judgment=judgment, model=identity, usage=Usage(), latency_ms=0,
                attempts=[Attempt(kind=identity.kind, model=identity.tag, valid=True,
                                  latency_ms=0)],
                prompt_version=self.prompt_version,
            )  # fmt: skip


async def build_requests(
    ideas: list[dict[str, Any]], evidence_limit: int, prompt_version: str = "m10-prompt@v2"
) -> list[dict[str, object]]:
    rubrics = load_rubrics(RUBRICS)
    capture = Capture(prompt_version)
    agents = ScoringAgents(rubrics, capture, prompt_version=prompt_version)
    retriever, _, _ = open_knowledge_base()
    rows: list[dict[str, object]] = []
    for probe in ideas:
        profile = StudentProfile(user_id="probe", **probe["profile"])
        # A limit of 0 is a deliberate no-evidence request: the knowledge base is not asked.
        evidence = (
            evidence_for(
                retriever,
                probe.get("text", ""),
                probe.get("evidence_limit", evidence_limit),
                bool(probe.get("poison")),
            )
            if probe.get("evidence_limit", evidence_limit) > 0
            else []
        )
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
                rows.append(
                    {
                        "probe": probe["id"],
                        "request_key": request_key(request),
                        "request": request.model_dump(mode="json"),
                    }
                )
    return rows


def attach_targets(rows: list[dict[str, object]], labels: dict[str, Any]) -> tuple[int, int]:
    """Add each reconciled human target to the row the labeller actually saw."""
    targets = {
        str(row["request_key"]): row["target"]
        for row in labels["rows"]
        if row.get("target") is not None
    }
    attached = 0
    for row in rows:
        target = targets.pop(str(row["request_key"]), None)
        if target is not None:
            row["target"] = target
            attached += 1
    return attached, len(targets)


def write_bundle(
    rows: list[dict[str, object]], manifest: dict[str, object], out: Path, name: str
) -> Path:
    """The zip the notebooks read: shared source, the prompt code, the requests, the manifest."""
    out.mkdir(parents=True, exist_ok=True)
    bundle = out / f"{name}.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted((ROOT / "shared").rglob("*.py")):
            archive.write(path, path.relative_to(ROOT).as_posix())
        for source in SOURCE_FILES:
            archive.write(ROOT / source, source)
        archive.writestr("data/requests.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        archive.writestr("data/manifest.json", json.dumps(manifest, indent=2))
    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=int, default=8)
    parser.add_argument("--ideas", type=Path, default=PROBE_FILE)
    parser.add_argument("--labels", type=Path, help="reconciled dev labels (m10_dev_set apply)")
    parser.add_argument("--name", default="ideaxis-m10-bundle", help="zip name without .zip")
    parser.add_argument("--out", type=Path, required=True, help="directory outside the repo")
    parser.add_argument(
        "--prompt-version",
        default="m10-prompt@v2",
        choices=["m10-prompt@v2", "m10-prompt@v3"],
        help="the prompt the notebook renders with (recorded in the manifest and every row)",
    )
    args = parser.parse_args()
    out = args.out.resolve()
    if ROOT in (out, *out.parents):
        raise SystemExit("The bundle contains third-party excerpts; write it outside the repo.")
    ideas = json.loads(args.ideas.read_text(encoding="utf-8"))["ideas"]
    rows = asyncio.run(build_requests(ideas, args.evidence))
    attached = stale = 0
    grade = "none"
    if args.labels:
        labels = json.loads(args.labels.read_text(encoding="utf-8"))
        attached, stale = attach_targets(rows, labels)
        grade = str(labels.get("grade", "unspecified"))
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
        "probes": len(ideas),
        "ideas_file": args.ideas.resolve().relative_to(ROOT).as_posix()
        if ROOT in args.ideas.resolve().parents
        else args.ideas.name,
        "labelled_requests": attached,
        "labels_not_matching_a_request": stale,
        "reference_grade": grade,
        "note": (
            f"{attached} request(s) carry a human reference target ({grade})."
            if attached
            else "Requests carry no labels."
        )
        + " Private: contains third-party excerpts.",
    }
    manifest["prompt_version"] = args.prompt_version
    bundle = write_bundle(rows, manifest, out, args.name)
    print(json.dumps(manifest, indent=2))
    print(f"bundle: {bundle}")


if __name__ == "__main__":
    main()
