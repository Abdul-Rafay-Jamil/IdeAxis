"""Exercise the running Validate workflow over HTTP: register, profile, validate, stream, read.

Start the four-service application first (see README). Evidence and scores are deterministic
mock fixtures. Use --default-only on a deployment with scenario markers disabled.
"""

import argparse
import json
import os
import secrets
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from shared.scoring_kind import scoring_kind

PROFILE = {
    "skills": ["Python", "React"],
    "hours_per_week": 10,
    "weeks_available": 12,
    "team_size": 2,
    "compute": "laptop",
    "goal": "portfolio",
    "interests": ["education"],
}


def call(
    base: str, method: str, path: str, body: object = None, token: str | None = None
) -> tuple[int, dict[str, Any]]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    request = Request(base.rstrip("/") + path, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            payload: dict[str, Any] = json.load(response)
            return response.status, payload
    except HTTPError as error:
        return error.code, json.load(error)


def stream_events(base: str, path: str, token: str, timeout: int = 30) -> list[dict[str, Any]]:
    request = Request(base.rstrip("/") + path, headers={"Authorization": f"Bearer {token}"})
    events = []
    with urlopen(request, timeout=timeout) as response:
        for raw in response:
            line = raw.decode().strip()
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"FAILED: {message}")
    print(f"ok: {message}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--default-only", action="store_true", help="expect the default GO fixture")
    parser.add_argument(
        "--delivery-profile", choices=("base", "knowledge", "scoring", "full"), default="base"
    )
    args = parser.parse_args()
    base = args.gateway
    live = args.delivery_profile != "base"
    idea_text = os.environ.get("IDEAXIS_DELIVERY_SMOKE_IDEA", "") if live else "Campus tutoring app"
    if live:
        expect(
            bool(idea_text.strip()) and "[mock:" not in idea_text.lower(),
            "configured a real-evidence smoke idea",
        )

    email = f"smoke-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(18)

    status, _ = call(base, "POST", "/auth/register", {"email": email, "password": password})
    expect(status == 201, "registered a new account")
    status, token_body = call(base, "POST", "/auth/login", {"email": email, "password": password})
    expect(status == 200, "logged in")
    token = token_body["access_token"]
    status, _ = call(base, "GET", "/profile")
    expect(status == 401, "protected routes reject anonymous requests")
    status, profile = call(base, "PUT", "/profile", PROFILE, token)
    expect(status == 200 and profile["version"] == 1, "created the student profile")

    scenarios = [("go", "GO")]
    if not args.default_only and not live:
        scenarios.extend(
            [("pivot", "PIVOT"), ("no_go", "NO-GO"), ("insufficient", "INSUFFICIENT_EVIDENCE")]
        )
    for scenario, decision in scenarios:
        marker = "" if args.default_only or live else f" [mock:{scenario}]"
        idea = {"idea_text": idea_text + marker}
        status, accepted = call(base, "POST", "/validate", idea, token)
        expect(status == 202, f"accepted a Validate run ({scenario})")
        events = stream_events(
            base,
            f"/runs/{accepted['run_id']}/events",
            token,
            timeout=920 if args.delivery_profile in {"scoring", "full"} else 60,
        )
        done = bool(events) and events[-1]["status"] == "succeeded"
        expect(done, f"progress stream ended in success ({scenario})")
        status, run = call(base, "GET", f"/runs/{accepted['run_id']}", None, token)
        expect(
            status == 200 and run["evidence_mode"] == ("live" if live else "mock"),
            "run evidence mode matches the selected delivery profile",
        )
        if not live:
            expect(run["verdict"]["verdict"] == decision, f"M11 returned {decision}")
        else:
            kinds = {
                scoring_kind(score["model"])
                for score in run["verdict"]["scores"]
                if score["evidence_ids"]
            }
            allowed = (
                {"pretrained", "finetuned"}
                if args.delivery_profile in {"scoring", "full"}
                else {"mock"}
            )
            expect(
                bool(kinds) and kinds <= allowed,
                "ended with cited scores from the expected scoring implementation",
            )

    status, ideas = call(base, "GET", "/ideas", None, token)
    expect(status == 200 and len(ideas["items"]) == len(scenarios), "listed the stored ideas")
    first = ideas["items"][-1]["idea"]["id"]
    status, versions = call(base, "GET", f"/ideas/{first}/versions", None, token)
    expect(status == 200 and versions["versions"][0]["verdict"] is not None, "read versions")
    print(f"Validate smoke test passed for delivery profile {args.delivery_profile}.")


if __name__ == "__main__":
    main()
