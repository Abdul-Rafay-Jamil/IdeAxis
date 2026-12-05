"""Run IdeAxis on loopback and smoke-test Discover without credentials or Docker."""

import argparse
import os
import secrets
import site
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx2
from fastapi import FastAPI
from pydantic import HttpUrl, SecretStr

from scripts.dev_stack import ROOT, wait_ready
from services.kb.embedding import HashingEmbedder
from services.kb.ingest import Ingestor
from services.kb.main import KbSettings, create_app
from services.kb.store import MemoryKnowledgeStore
from shared.schemas.api import ProfileInput, RunView
from shared.schemas.discovery import DiscoverAccepted
from shared.schemas.ideas import Compute, Goal
from shared.schemas.kb import ScoutRecord
from shared.schemas.runs import RunState

PROFILE = ProfileInput(
    skills=["Python", "React"],
    hours_per_week=10,
    weeks_available=12,
    team_size=2,
    compute=Compute.LAPTOP,
    goal=Goal.PORTFOLIO,
    interests=["education"],
)


def fixture_kb(token: str, *, empty: bool = False) -> FastAPI:
    store = MemoryKnowledgeStore()
    embedder = HashingEmbedder()
    date = datetime(2026, 11, 12, tzinfo=UTC)
    if not empty:
        topics = {
            "recipe": "Recipe meal planning is too slow for allergies and nutrition.",
            "study": "Study flashcard scheduling is too complex for education and revision.",
            "weather": "Weather radar alerts are missing rainfall and forecast notifications.",
        }
        records = [
            ScoutRecord(
                source="github",
                source_record_id=f"{topic}-{index}",
                url=HttpUrl(f"https://github.com/ideaxis-fixture/{topic}-{index}"),
                title=f"{topic.title()} project {index}",
                tags=[topic],
                summary=summary,
                published_at=date,
                fetched_at=date,
            )
            for topic, summary in topics.items()
            for index in range(5)
        ]
        Ingestor(store, embedder).ingest(records, "manual")
    else:
        store.set_embedding_meta(embedder.version, embedder.dimension)
    settings = KbSettings(internal_token=SecretStr(token), database_url=SecretStr("fixture"))
    return create_app(settings, store=store, embedder=embedder)


def create_fixture_kb() -> FastAPI:
    return fixture_kb(os.environ["IDEAXIS_KB_INTERNAL_TOKEN"])


def exercise(gateway_url: str) -> RunView:
    with httpx2.Client(base_url=gateway_url, timeout=10, trust_env=False) as client:
        credentials = {"email": "discover@example.test", "password": secrets.token_urlsafe(20)}
        client.post("/auth/register", json=credentials).raise_for_status()
        response = client.post("/auth/login", json=credentials).raise_for_status()
        client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
        client.put("/profile", json=PROFILE.model_dump(mode="json")).raise_for_status()
        response = client.post("/discover", json={"max_ideas": 3}).raise_for_status()
        accepted = DiscoverAccepted.model_validate(response.json())
        assert accepted.status == RunState.WAITING_FOR_APPROVAL
        path = f"/runs/{accepted.run_id}"
        client.post(path + "/approve", json={"approve": True}).raise_for_status()
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            response = client.get(path).raise_for_status()
            run = RunView.model_validate(response.json())
            if run.status in {RunState.SUCCEEDED, RunState.FAILED, RunState.CANCELLED}:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Discover smoke did not finish within 45 seconds")
        assert run.status == RunState.SUCCEEDED, run.error
        assert run.discovery and run.discovery.debate and run.ranked_ideas
        assert all(niche.trend == "insufficient_data" for niche in run.discovery.analysis.niches)
        assert all(run.discovery.validation_evidence[idea.idea_id] for idea in run.ranked_ideas)
        assert "Discovery finished" in client.get(path + "/events").raise_for_status().text
        trace = client.get(path + "/traces").raise_for_status().json()["items"]
        assert {"m7_analysis", "m6_citations", "m8_debate", "verdict_engine"} <= {
            item["agent"] for item in trace
        }
        for idea in run.ranked_ideas:
            history = client.get(f"/ideas/{idea.idea_id}/versions").raise_for_status().json()
            assert history["idea"]["source"] == "generated"
            assert history["versions"][0]["verdict"]["run_id"] == accepted.run_id
        return run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18400, help="first of nine local ports")
    args = parser.parse_args()
    factories = {
        "VERDICT": "services.verdict.main:create_app",
        "PROFILE": "services.profile.main:create_app",
        "KB": "scripts.smoke_discover:create_fixture_kb",
        "ANALYST": "services.analyst.main:create_app",
        "IDEATION": "services.ideation.main:create_app",
        "MODEL": "services.model.main:create_app",
        "SCORERS": "services.scorers.main:create_app",
        "ORCHESTRATOR": "services.orchestrator.main:create_app",
        "GATEWAY": "services.gateway.main:create_app",
    }
    ports = {name: args.port + index for index, name in enumerate(factories)}
    urls = {name: f"http://127.0.0.1:{port}" for name, port in ports.items()}
    token = secrets.token_urlsafe(48)
    python = sys.executable
    module_paths: dict[str, str] = {}
    if sys.platform == "win32" and sys.prefix != sys.base_prefix:
        # Own the actual process holding SQLite, rather than the venv launcher.
        python = str(Path(sys.base_prefix) / "python.exe")
        module_paths["PYTHONPATH"] = os.pathsep.join(site.getsitepackages())
    with TemporaryDirectory(prefix="ideaxis-discover-", dir=Path.cwd()) as directory:
        env = {
            **module_paths,
            "SystemRoot": os.environ.get("SystemRoot", ""),
            "PATH": os.environ.get("PATH", ""),
            "TEMP": directory,
            "TMP": directory,
            **{f"IDEAXIS_{name}_INTERNAL_TOKEN": token for name in factories},
            **{f"IDEAXIS_{name}_LOG_LEVEL": "WARNING" for name in factories},
            "IDEAXIS_PROFILE_AUTH_SECRET": secrets.token_urlsafe(48),
            "IDEAXIS_PROFILE_DATABASE_URL": f"sqlite:///{Path(directory).as_posix()}/smoke.sqlite",
            "IDEAXIS_PROFILE_EVIDENCE_MODE": "live",
            "IDEAXIS_PROFILE_SCORING_MODE": "model",
            "IDEAXIS_ANALYST_KB_URL": urls["KB"],
            "IDEAXIS_MODEL_PROVIDER": "fixture",
            "IDEAXIS_MODEL_FALLBACK": "none",
            "IDEAXIS_SCORERS_MODEL_URL": urls["MODEL"],
            "IDEAXIS_ORCHESTRATOR_EVIDENCE_PROVIDER": "m6",
            "IDEAXIS_ORCHESTRATOR_SCORER_PROVIDER": "m9",
            "IDEAXIS_ORCHESTRATOR_RUBRICS_VERSION": "rubrics@v2",
            **{
                f"IDEAXIS_ORCHESTRATOR_{name}_URL": urls[name]
                for name in ("PROFILE", "VERDICT", "KB", "ANALYST", "IDEATION", "SCORERS")
            },
            "IDEAXIS_GATEWAY_PROFILE_URL": urls["PROFILE"],
            "IDEAXIS_GATEWAY_ORCHESTRATOR_URL": urls["ORCHESTRATOR"],
        }
        subprocess.run(
            [python, "-m", "alembic", "upgrade", "head"],
            cwd=ROOT,
            env=env,
            check=True,
        )
        processes: list[subprocess.Popen[bytes]] = []
        try:
            for name, factory in factories.items():
                processes.append(
                    subprocess.Popen(
                        [
                            python,
                            "-m",
                            "uvicorn",
                            factory,
                            "--factory",
                            "--host",
                            "127.0.0.1",
                            "--port",
                            str(ports[name]),
                            "--log-level",
                            "warning",
                        ],
                        cwd=ROOT,
                        env=env,
                    )
                )
            wait_ready(urls["GATEWAY"])
            run = exercise(urls["GATEWAY"])
            print(f"Discover smoke passed: {len(run.ranked_ideas or [])} ranked fixture verdicts.")
        finally:
            for process in processes:
                if process.poll() is None:
                    process.terminate()
            for process in processes:
                process.wait(timeout=10)


if __name__ == "__main__":
    main()
