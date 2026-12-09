"""Run IdeAxis natively with the REAL knowledge base and the fine-tuned scoring model.

Unlike ``smoke_discover`` (fixtures), this starts:

- the M6 knowledge-base service on the checksummed 3,541-card snapshot with the real BGE
  embedder (in memory, no PostgreSQL),
- llama.cpp serving the verified fine-tuned GGUF, behind M10 with prompt ``m10-prompt@v3``,
- M9 scorers, M7, M8 (rule-based roles; the scoring model is not an idea generator), M12, M11,
  M2, M3 and the M1 gateway.

    python -m scripts.real_stack --gguf <dir>/qwen3-1.7b-ft-q4_k_m.gguf --serve
    python -m scripts.real_stack --gguf <dir>/qwen3-1.7b-ft-q4_k_m.gguf --journey out.json

Nothing is mocked in the scoring path. If the weights fail verification or llama.cpp does not
become ready, the script stops and says why; it never falls back to another model. CPU inference
is slow (minutes per verdict), so the Discover and scoring deadlines are raised. Development use.
"""

import argparse
import json
import os
import secrets
import site
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.request import urlopen

import httpx2
from fastapi import FastAPI
from pydantic import SecretStr

from scripts.dev_stack import ROOT, wait_ready
from services.kb.embedding import FastEmbedEmbedder
from services.kb.main import KbSettings, create_app
from services.kb.snapshot import load_into
from services.kb.store import MemoryKnowledgeStore
from services.model.verify_weights import verify

PROFILE = {
    "skills": ["Python", "React", "SQL"], "hours_per_week": 10, "weeks_available": 12,
    "team_size": 2, "compute": "laptop", "goal": "portfolio", "interests": ["education"],
}  # fmt: skip
MODEL_ID = "qwen3-1.7b-ft-q4_k_m"
PROMPT = "m10-prompt@v3"
DEFAULT_LLAMA = Path(
    os.environ.get(
        "IDEAXIS_LLAMA_SERVER", "E:/ideaxis-artifacts/m10/llama.cpp-b12973/llama-server.exe"
    )
)
DEFAULT_SNAPSHOT = Path(
    os.environ.get("IDEAXIS_SNAPSHOT_DIR", "E:/ideaxis-artifacts/data/snapshot")
)
DEFAULT_MODELS = Path(os.environ.get("IDEAXIS_KB_MODELS_DIR", "E:/ideaxis-artifacts/models"))


def create_real_kb() -> FastAPI:
    """M6 on the real snapshot with the real pinned embedder. Raises if either is unavailable."""
    models = Path(os.environ["IDEAXIS_KB_MODELS_DIR"])
    embedder = FastEmbedEmbedder(models, threads=2)
    store = MemoryKnowledgeStore()
    load_into(store, Path(os.environ["IDEAXIS_SNAPSHOT_DIR"]), expected_model=embedder.version)
    settings = KbSettings(
        internal_token=SecretStr(os.environ["IDEAXIS_KB_INTERNAL_TOKEN"]),
        database_url=SecretStr("snapshot"),
        models_dir=models,
    )
    return create_app(settings, store=store, embedder=embedder)


def start_llama(
    llama: Path, gguf: Path, port: int, ctx: int, threads: int
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [str(llama), "-m", str(gguf), "--host", "127.0.0.1", "--port", str(port),
         "--ctx-size", str(ctx), "--parallel", "1", "--threads", str(threads),
         "--jinja", "--no-ui"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip


def wait_url(url: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urlopen(url, timeout=3).close()
            return True
        except OSError:
            time.sleep(1)
    return False


def poll(client: httpx2.Client, run_id: str, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run: dict[str, Any] = client.get(f"/runs/{run_id}").raise_for_status().json()
        if run["status"] in {"succeeded", "failed", "cancelled"}:
            return run
        time.sleep(3)
    raise RuntimeError(f"run {run_id} did not finish within {timeout:.0f}s")


def journey(
    gateway: str, wait: float, interests: list[str], save: Callable[[dict[str, Any]], None]
) -> dict[str, Any]:
    """Profile, Discover, pick an idea, RAG-backed Validate, verdict, challenge and refine."""
    out: dict[str, Any] = {}
    profile = {
        "skills": ["Python", "React", "SQL"], "hours_per_week": 10, "weeks_available": 12,
        "team_size": 2, "compute": "laptop", "goal": "portfolio", "interests": interests,
    }  # fmt: skip
    with httpx2.Client(base_url=gateway, timeout=30, trust_env=False) as client:
        creds = {
            "email": f"real.{secrets.token_hex(4)}@example.test",
            "password": secrets.token_urlsafe(20),
        }
        client.post("/auth/register", json=creds).raise_for_status()
        token = client.post("/auth/login", json=creds).raise_for_status().json()["access_token"]
        client.headers["Authorization"] = "Bearer " + token
        client.put("/profile", json=profile).raise_for_status()
        out["profile"] = profile

        started = time.monotonic()
        accepted = client.post("/discover", json={"max_ideas": 1}).raise_for_status().json()
        run = poll(client, accepted["run_id"], wait)
        out["discover"] = {"status": run["status"], "error": run.get("error"),
                           "seconds": round(time.monotonic() - started), "run": run}  # fmt: skip
        save(out)
        save(out)
        if run["status"] != "succeeded" or not run.get("ranked_ideas"):
            return out
        picked = run["ranked_ideas"][0]
        idea_id = picked["idea_id"]

        started = time.monotonic()
        history = client.get(f"/ideas/{idea_id}/versions").raise_for_status().json()
        text = history["versions"][0]["version"]["text"]
        validated = (
            client.post("/validate", json={"idea_text": text, "title": picked.get("title")})
            .raise_for_status()
            .json()
        )
        baseline = poll(client, validated["run_id"], wait)
        out["validate"] = {"status": baseline["status"], "error": baseline.get("error"),
                           "seconds": round(time.monotonic() - started), "run": baseline}  # fmt: skip  # noqa: E501
        save(out)
        if baseline["status"] != "succeeded" or not baseline.get("verdict"):
            return out

        # Refine: the same idea with a narrowed scope becomes version 2 and is scored again.
        started = time.monotonic()
        refined_text = text.rstrip(". ") + ". Focus on one narrow, well-defined user group first."
        refined = (
            client.post(
                "/validate",
                json={
                    "idea_text": refined_text,
                    "idea_id": validated["idea_id"],
                    "base_version": 1,
                },
            )
            .raise_for_status()
            .json()
        )
        second = poll(client, refined["run_id"], wait)
        out["refine"] = {"status": second["status"], "error": second.get("error"),
                         "seconds": round(time.monotonic() - started), "run": second}  # fmt: skip
        save(out)

        # Challenge: cite a retrieved excerpt against the competition dimension.
        # Challenge the latest evaluated verdict (an INSUFFICIENT_EVIDENCE baseline has no scores).
        target = second if second.get("verdict") and second["verdict"].get("score") else baseline
        target_version = 2 if target is second else 1
        item = next(
            (e for review in target.get("reviews", []) for e in review.get("evidence", [])), None
        )
        if item:
            body = {
                "base_run_id": target["run_id"],
                "version": target_version, "dimension": "competition",
                "kind": "counterevidence", "evidence_ids": [item["evidence_id"]],
                "excerpt": item["quote"][:250],
            }  # fmt: skip
            queued = client.post(f"/ideas/{validated['idea_id']}/challenge", json=body)
            if queued.status_code < 300:
                out["challenge"] = poll(client, queued.json()["run_id"], wait)
            else:
                out["challenge"] = {
                    "status": f"rejected_http_{queued.status_code}",
                    "body": queued.text[:300],
                }
        save(out)
        versions = client.get(f"/ideas/{validated['idea_id']}/versions").raise_for_status().json()
        out["versions"] = [v["version"]["version"] for v in versions["versions"]]
    save(out)
    return out


def concurrent_validate(gateway: str, wait: float, users: int) -> dict[str, Any]:
    """Several users validate at once. Every run must finish: the model queues, never drops."""
    import threading

    results: dict[str, Any] = {}

    def one(number: int) -> None:
        with httpx2.Client(base_url=gateway, timeout=30, trust_env=False) as client:
            creds = {
                "email": f"conc{number}.{secrets.token_hex(3)}@example.test",
                "password": secrets.token_urlsafe(20),
            }
            client.post("/auth/register", json=creds).raise_for_status()
            token = client.post("/auth/login", json=creds).raise_for_status().json()
            client.headers["Authorization"] = "Bearer " + token["access_token"]
            client.put("/profile", json=PROFILE).raise_for_status()
            text = (
                f"Meeting notes summariser {number} that turns notes into action items for teams."
            )
            accepted = client.post("/validate", json={"idea_text": text}).raise_for_status().json()
            run = poll(client, accepted["run_id"], wait)
            verdict = run.get("verdict") or {}
            results[f"user{number}"] = {
                "status": run["status"], "error": run.get("error"),
                "verdict": verdict.get("verdict"), "score": verdict.get("score"),
            }  # fmt: skip

    started = time.monotonic()
    threads = [threading.Thread(target=one, args=(n,)) for n in range(users)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return {"users": users, "seconds": round(time.monotonic() - started), "runs": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gguf", type=Path, required=True, help="fine-tuned GGUF, verified first")
    parser.add_argument("--model-id", default=MODEL_ID)
    parser.add_argument("--llama-server", type=Path, default=DEFAULT_LLAMA)
    parser.add_argument("--llama-port", type=int, default=18080)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--models-dir", type=Path, default=DEFAULT_MODELS)
    parser.add_argument("--port", type=int, default=19200, help="first local service port")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--serve", action="store_true", help="keep the stack up for the website")
    parser.add_argument("--journey", type=Path, help="run the end-to-end journey; write JSON here")
    parser.add_argument("--concurrency-test", type=Path, help="2 users at once; write JSON here")
    parser.add_argument("--users", type=int, default=2, help="users for --concurrency-test")
    parser.add_argument("--wait", type=float, default=2400, help="seconds allowed per run")
    parser.add_argument("--interests", default="education,developer tools")
    args = parser.parse_args()

    problem = verify(args.gguf.parent, args.model_id, artifact=args.gguf.name)
    if problem:
        raise SystemExit(f"Refusing to start: fine-tuned weights not verified: {problem}")
    factories = {
        "VERDICT": "services.verdict.main:create_app",
        "PROFILE": "services.profile.main:create_app",
        "KB": "scripts.real_stack:create_real_kb",
        "ANALYST": "services.analyst.main:create_app",
        "IDEATION": "services.ideation.main:create_app",
        "MODEL": "services.model.main:create_app",
        "SCORERS": "services.scorers.main:create_app",
        "CRITIC": "services.critic.main:create_app",
        "ORCHESTRATOR": "services.orchestrator.main:create_app",
        "GATEWAY": "services.gateway.main:create_app",
    }
    ports = {name: args.port + index for index, name in enumerate(factories)}
    urls = {name: f"http://127.0.0.1:{port}" for name, port in ports.items()}
    token = secrets.token_urlsafe(48)
    python = sys.executable
    module_paths: dict[str, str] = {}
    if sys.platform == "win32" and sys.prefix != sys.base_prefix:
        python = str(Path(sys.base_prefix) / "python.exe")
        module_paths["PYTHONPATH"] = os.pathsep.join(site.getsitepackages())
    llama = start_llama(args.llama_server, args.gguf, args.llama_port, 4096, args.threads)
    processes: list[subprocess.Popen[bytes]] = []
    with TemporaryDirectory(prefix="ideaxis-real-", dir=Path.cwd()) as directory:
        env = {
            **module_paths,
            "SystemRoot": os.environ.get("SystemRoot", ""),
            "PATH": os.environ.get("PATH", ""),
            "TEMP": directory, "TMP": directory,
            **{f"IDEAXIS_{name}_INTERNAL_TOKEN": token for name in factories},
            **{f"IDEAXIS_{name}_LOG_LEVEL": "WARNING" for name in factories},
            "IDEAXIS_PROFILE_AUTH_SECRET": secrets.token_urlsafe(48),
            "IDEAXIS_PROFILE_DATABASE_URL": f"sqlite:///{Path(directory).as_posix()}/real.sqlite",
            "IDEAXIS_PROFILE_EVIDENCE_MODE": "live",
            "IDEAXIS_PROFILE_SCORING_MODE": "model",
            "IDEAXIS_SNAPSHOT_DIR": str(args.snapshot),
            "IDEAXIS_KB_MODELS_DIR": str(args.models_dir),
            "IDEAXIS_ANALYST_KB_URL": urls["KB"],
            "IDEAXIS_MODEL_PROVIDER": "llamacpp",
            "IDEAXIS_MODEL_MODEL_ID": args.model_id,
            "IDEAXIS_MODEL_RUNTIME_URL": f"http://127.0.0.1:{args.llama_port}",
            "IDEAXIS_MODEL_PROMPT_VERSION": PROMPT,
            "IDEAXIS_MODEL_FALLBACK": "none",
            "IDEAXIS_MODEL_GENERATION_TIMEOUT_SECONDS": "300",
            "IDEAXIS_MODEL_QUEUE_TIMEOUT_SECONDS": "1800",
            # One CPU model slot serves every run; several runs need a deep queue, not 503s.
            "IDEAXIS_MODEL_MAX_QUEUE": "48",
            "IDEAXIS_SCORERS_MODEL_URL": urls["MODEL"],
            # A call can queue behind other users' calls on the one CPU slot: wait up to 30 minutes.
            "IDEAXIS_SCORERS_MODEL_TIMEOUT_SECONDS": "1800",
            "IDEAXIS_SCORERS_PROMPT_VERSION": PROMPT,
            "IDEAXIS_CRITIC_KB_URL": urls["KB"],
            "IDEAXIS_ORCHESTRATOR_EVIDENCE_PROVIDER": "m6",
            "IDEAXIS_ORCHESTRATOR_SCORER_PROVIDER": "m9",
            "IDEAXIS_ORCHESTRATOR_RUBRICS_VERSION": "rubrics@v2",
            "IDEAXIS_ORCHESTRATOR_SCORER_TIMEOUT_SECONDS": "1800",
            "IDEAXIS_ORCHESTRATOR_STALE_RUNNING_SECONDS": "7200",
            "IDEAXIS_ORCHESTRATOR_DISCOVER_TIMEOUT_SECONDS": "3000",
            "IDEAXIS_ORCHESTRATOR_CHALLENGE_TIMEOUT_SECONDS": "1800",
            "IDEAXIS_ORCHESTRATOR_CRITIC_URL": urls["CRITIC"],
            **{
                f"IDEAXIS_ORCHESTRATOR_{name}_URL": urls[name]
                for name in ("PROFILE", "VERDICT", "KB", "ANALYST", "IDEATION", "SCORERS")
            },
            "IDEAXIS_GATEWAY_PROFILE_URL": urls["PROFILE"],
            "IDEAXIS_GATEWAY_ORCHESTRATOR_URL": urls["ORCHESTRATOR"],
        }  # fmt: skip
        try:
            if not wait_url(f"http://127.0.0.1:{args.llama_port}/health", 240):
                raise SystemExit("llama.cpp did not load the fine-tuned model within 240 s")
            subprocess.run(
                [python, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True
            )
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
                    )  # fmt: skip
                )
            wait_ready(urls["MODEL"], timeout=60)
            wait_ready(urls["GATEWAY"], timeout=180)
            print(f"Real stack ready: gateway {urls['GATEWAY']}, model {args.model_id}", flush=True)
            if args.serve:
                for process in processes:
                    process.wait()
                return
            if args.concurrency_test:
                outcome = concurrent_validate(urls["GATEWAY"], args.wait, args.users)
                args.concurrency_test.write_text(json.dumps(outcome, indent=2), encoding="utf-8")
                print(json.dumps(outcome))
            if args.journey:

                def save(partial: dict[str, Any]) -> None:
                    args.journey.write_text(
                        json.dumps(partial, indent=2, default=str), encoding="utf-8"
                    )

                journey(urls["GATEWAY"], args.wait, args.interests.split(","), save)
                print(f"Journey record -> {args.journey}")
        except KeyboardInterrupt:
            pass
        finally:
            for process in [*processes, llama]:
                if process.poll() is None:
                    process.terminate()
            for process in [*processes, llama]:
                process.wait(timeout=15)


if __name__ == "__main__":
    main()
