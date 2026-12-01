"""Run M11, M2, M3 and M1 natively as four processes for local development.

Uses a throwaway SQLite file, freshly generated secrets, the in-memory cache and the mock
evidence adapters with scenario markers enabled. Development only. Press Ctrl+C to stop.

    python scripts/dev_stack.py              # gateway on 127.0.0.1:8000
    python scripts/smoke_validate.py --gateway http://127.0.0.1:8000
"""

import argparse
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def wait_ready(url: str, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urlopen(url + "/ready", timeout=2).close()
            return
        except OSError:
            time.sleep(0.3)
    raise SystemExit(f"{url} did not become ready")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000, help="gateway port; others follow")
    args = parser.parse_args()
    gateway, profile, orchestrator, verdict = (args.port + n for n in range(4))
    workdir = Path(tempfile.mkdtemp(prefix="ideaxis-dev-"))
    token = secrets.token_urlsafe(48)
    env = {
        **os.environ,
        "IDEAXIS_PROFILE_DATABASE_URL": f"sqlite:///{(workdir / 'dev.sqlite').as_posix()}",
        "IDEAXIS_PROFILE_AUTH_SECRET": secrets.token_urlsafe(48),
        "IDEAXIS_PROFILE_INTERNAL_TOKEN": token,
        "IDEAXIS_VERDICT_INTERNAL_TOKEN": token,
        "IDEAXIS_ORCHESTRATOR_INTERNAL_TOKEN": token,
        "IDEAXIS_ORCHESTRATOR_PROFILE_URL": f"http://127.0.0.1:{profile}",
        "IDEAXIS_ORCHESTRATOR_VERDICT_URL": f"http://127.0.0.1:{verdict}",
        "IDEAXIS_ORCHESTRATOR_MOCK_MARKERS_ENABLED": "true",
        "IDEAXIS_GATEWAY_PROFILE_URL": f"http://127.0.0.1:{profile}",
        "IDEAXIS_GATEWAY_ORCHESTRATOR_URL": f"http://127.0.0.1:{orchestrator}",
        "IDEAXIS_GATEWAY_INTERNAL_TOKEN": token,
    }
    python = sys.executable
    subprocess.run([python, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True)
    services = [
        ("verdict", "services.verdict.main", verdict),
        ("profile", "services.profile.main", profile),
        ("orchestrator", "services.orchestrator.main", orchestrator),
        ("gateway", "services.gateway.main", gateway),
    ]
    processes = []
    try:
        for name, module, port in services:
            command = [python, "-m", "uvicorn", f"{module}:create_app", "--factory"]
            command += ["--host", "127.0.0.1", "--port", str(port), "--no-access-log"]
            processes.append(subprocess.Popen(command, cwd=ROOT, env=env))
            wait_ready(f"http://127.0.0.1:{port}") if name == "verdict" else None
        wait_ready(f"http://127.0.0.1:{gateway}")
        print(f"IdeAxis dev stack ready. Gateway: http://127.0.0.1:{gateway}/docs", flush=True)
        for process in processes:
            process.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=10)


if __name__ == "__main__":
    main()
