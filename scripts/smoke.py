"""Check running services against the synthetic portfolio example."""

import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "portfolio-verdict.json"


def fetch(base: str, path: str, data: bytes | None = None) -> dict[str, object]:
    request = Request(
        base.rstrip("/") + path,
        data=data,
        headers={
            "Content-Type": "application/json",
        },
    )
    with urlopen(request, timeout=5) as response:
        payload: dict[str, object] = json.load(response)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--verdict", required=True)
    args = parser.parse_args()
    for service in ("gateway", "verdict"):
        for endpoint, status in (("/health", "ok"), ("/ready", "ready")):
            payload = fetch(getattr(args, service), endpoint)
            if payload != {"status": status, "service": service}:
                raise SystemExit(f"{service} {endpoint}: unexpected payload {payload}")
            print(f"{service} {endpoint}: HTTP 200, {status}")
    verdict = fetch(args.verdict, "/verdict", FIXTURE.read_bytes())
    checks = {"verdict": "GO", "score": 70.5, "confidence": 0.74, "stability": None}
    if any(verdict.get(field) != value for field, value in checks.items()):
        raise SystemExit(f"Unexpected worked-example verdict: {verdict}")
    print("verdict /verdict: HTTP 200, GO, score 70.5, confidence 0.74")


if __name__ == "__main__":
    main()
