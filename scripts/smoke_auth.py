"""Exercise real M1/M2 browser sessions on dedicated loopback PostgreSQL and Redis."""

import argparse
import os
import secrets
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx2
from sqlalchemy import text
from sqlalchemy.engine import make_url

from scripts.dev_stack import ROOT, wait_ready
from services.gateway.routes import SESSION_COOKIE
from services.profile.db import create_db_engine

BROWSER = {"X-IdeAxis-Client": "browser"}
DRAFT = {"interests": ["Education"], "skills": ["Python"]}
PROFILE = {
    **DRAFT,
    "goal": "portfolio",
    "team_size": 1,
    "compute": "laptop",
    "hours_per_week": 12,
    "weeks_available": 8,
}


@contextmanager
def servers(port: int, env: dict[str, str]) -> Iterator[str]:
    processes: list[subprocess.Popen[bytes]] = []
    try:
        for service, service_port in (("profile", port), ("gateway", port + 1)):
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        f"services.{service}.main:create_app",
                        "--factory",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(service_port),
                        "--log-level",
                        "warning",
                    ],
                    cwd=ROOT,
                    env=env,
                )
            )
        wait_ready(f"http://127.0.0.1:{port}")
        gateway = f"http://127.0.0.1:{port + 1}"
        deadline = time.monotonic() + 15
        while True:
            if any(process.poll() is not None for process in processes):
                raise RuntimeError("An auth smoke server exited")
            try:
                if httpx2.get(f"{gateway}/health", timeout=1).is_success:
                    break
            except httpx2.TransportError:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError("The auth smoke gateway did not start")
            time.sleep(0.15)
        yield gateway
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)


def exercise_restart(port: int, env: dict[str, str]) -> None:
    credentials = {
        "email": f"restart.{secrets.token_hex(8)}@example.test",
        "password": secrets.token_urlsafe(24),
    }
    with servers(port, env) as gateway, httpx2.Client(base_url=gateway, timeout=10) as client:
        response = client.post("/auth/session/register", json=credentials, headers=BROWSER)
        assert response.status_code == 201, response.status_code
        token = response.cookies[SESSION_COOKIE]
        auth = {**BROWSER, "Cookie": f"{SESSION_COOKIE}={token}"}
        client.put("/onboarding", json=DRAFT, headers=auth).raise_for_status()
    with servers(port, env) as gateway, httpx2.Client(base_url=gateway, timeout=10) as client:
        assert client.get("/auth/session", headers=auth).json()["email"] == credentials["email"]
        assert client.get("/onboarding", headers=auth).json()["draft"] == DRAFT
        saved = client.put("/profile", json=PROFILE, headers=auth)
        saved.raise_for_status()
        client.delete("/auth/session", headers=auth).raise_for_status()
    with servers(port, env) as gateway, httpx2.Client(base_url=gateway, timeout=10) as client:
        assert client.get("/profile", headers=auth).status_code == 401
        assert client.get("/profile").status_code == 401
        response = client.post("/auth/session", json=credentials, headers=BROWSER)
        response.raise_for_status()
        fresh = response.cookies[SESSION_COOKIE]
        profile = client.get("/profile", headers={"Cookie": f"{SESSION_COOKIE}={fresh}"}).json()
        assert profile["hours_per_week"] == 12
    engine = create_db_engine(env["IDEAXIS_PROFILE_DATABASE_URL"])
    try:
        with engine.connect() as connection:
            stored = connection.execute(
                text("SELECT password_hash FROM users WHERE email=:email"),
                {"email": credentials["email"]},
            ).scalar_one()
        assert stored.startswith("$argon2id$") and credentials["password"] not in stored
    finally:
        engine.dispose()
    print("PostgreSQL auth smoke passed across two M1/M2 process restarts.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18740, help="M2 port, with M1 on the next port")
    parser.add_argument("--serve", action="store_true", help="serve M1/M2 for browser tests")
    args = parser.parse_args()
    database_url = os.environ["IDEAXIS_AUTH_SMOKE_DATABASE_URL"]
    redis_url = os.environ["IDEAXIS_AUTH_SMOKE_REDIS_URL"]
    database = make_url(database_url)
    if (
        database.get_backend_name() != "postgresql"
        or database.host != "127.0.0.1"
        or not (database.database or "").startswith("ideaxis_auth_")
        or not redis_url.startswith("redis://127.0.0.1:")
    ):
        parser.error("Use dedicated loopback PostgreSQL (ideaxis_auth_*) and Redis test instances.")
    token = secrets.token_urlsafe(48)
    env = {
        **os.environ,
        "IDEAXIS_PROFILE_DATABASE_URL": database_url,
        "IDEAXIS_PROFILE_REDIS_URL": redis_url,
        "IDEAXIS_PROFILE_AUTH_SECRET": secrets.token_urlsafe(48),
        "IDEAXIS_PROFILE_INTERNAL_TOKEN": token,
        "IDEAXIS_GATEWAY_INTERNAL_TOKEN": token,
        "IDEAXIS_GATEWAY_PROFILE_URL": f"http://127.0.0.1:{args.port}",
        "IDEAXIS_GATEWAY_ORCHESTRATOR_URL": f"http://127.0.0.1:{args.port}",
        "IDEAXIS_PROFILE_LOG_LEVEL": "WARNING",
        "IDEAXIS_GATEWAY_LOG_LEVEL": "WARNING",
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True
    )
    if args.serve:
        try:
            with servers(args.port, env) as gateway:
                print(f"Browser auth gateway ready at {gateway}", flush=True)
                while True:
                    time.sleep(1)
        except KeyboardInterrupt:
            return
    else:
        exercise_restart(args.port, env)


if __name__ == "__main__":
    main()
