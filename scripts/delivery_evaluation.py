"""Run native fixture checks and enforce the separately versioned release evaluation gate."""

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

from scripts.delivery import ARTIFACTS, DeliveryError, command, revision, write_report

REQUIRED = {"retrieval", "model", "agenticops", "human_verdict"}
POLICY = Path("eval/delivery-baseline.json")
REPORT = ARTIFACTS / "evaluation.json"


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def finite(value: object) -> bool:
    return type(value) in (int, float) and isinstance(value, int | float) and math.isfinite(value)


def compare(policy: dict[str, Any], candidate: dict[str, Any], source: str) -> list[str]:
    if (
        policy["schema_version"] != candidate["schema_version"]
        or policy["schema_version"] != 1
        or policy["baseline_version"] != candidate["baseline_version"]
        or source != candidate["revision"]
        or not policy["baseline_version"]
        or set(policy["suites"]) != REQUIRED
        or set(candidate["suites"]) != REQUIRED
    ):
        raise DeliveryError("Incompatible baseline, candidate revision or evaluation suite set.")
    failures = []
    for suite in sorted(REQUIRED):
        expected, observed = policy["suites"][suite], candidate["suites"][suite]
        if (
            not expected["dataset_version"]
            or expected["dataset_version"] != observed["dataset_version"]
            or not expected["metrics"]
            or set(expected["metrics"]) != set(observed["metrics"])
        ):
            raise DeliveryError(f"Incompatible dataset or metric set for {suite}.")
        for metric, rule in sorted(expected["metrics"].items()):
            actual = observed["metrics"][metric]
            threshold = rule["threshold"]
            direction = rule["direction"]
            if not finite(actual) or not finite(threshold) or direction not in ("min", "max"):
                raise DeliveryError(f"Invalid evaluation measurement or threshold for {suite}.")
            if (direction == "min" and actual < threshold) or (
                direction == "max" and actual > threshold
            ):
                failures.append(f"{suite}.{metric}")
    return failures


def private_retrieval(report: dict[str, Any]) -> None:
    from scripts.delivery import DIGEST

    report["private_retrieval"] = "unavailable"
    if not os.environ.get("IDEAXIS_SNAPSHOT_DIR"):
        return
    root = Path(os.environ["IDEAXIS_SNAPSHOT_DIR"]).resolve()
    models = Path(os.environ.get("IDEAXIS_KB_MODELS_DIR", "")).resolve()
    if root.is_relative_to(Path.cwd()) or models.is_relative_to(Path.cwd()):
        raise DeliveryError(
            "Use operator-managed private directories outside the Jenkins workspace."
        )
    expected = os.environ.get("IDEAXIS_SNAPSHOT_DIGEST", "")
    if not DIGEST.fullmatch(expected):
        raise DeliveryError("Set the independently approved private snapshot digest.")
    from hashlib import file_digest

    with (root / "cards.jsonl.gz").open("rb") as stream:
        if f"sha256:{file_digest(stream, 'sha256').hexdigest()}" != expected:
            raise DeliveryError(
                "The private retrieval snapshot does not match the approved digest."
            )
    env = os.environ.copy()
    env.pop("IDEAXIS_KB_DATABASE_URL", None)
    env["HF_HUB_OFFLINE"] = "1"
    report["private_retrieval"] = "development_not_passed"
    command(sys.executable, "-m", "scripts.eval_retrieval", "--gate", env=env)
    report["private_retrieval"] = "development_passed"


def evaluate(mode: str, candidate_path: Path | None) -> None:
    report: dict[str, Any] = {"mode": mode, "fixtures": "not_passed", "mandatory": "unavailable"}
    try:
        source = revision()
        report["revision"] = source
        command(
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--junitxml",
            str(ARTIFACTS / "nightly-fixtures.xml"),
            "tests/test_verdict_analysis.py",
            "tests/test_workflow.py",
            "tests/test_verdict_calibration.py",
        )
        command(
            sys.executable,
            "-m",
            "scripts.evaluate_agenticops",
            "behavior",
            "--output",
            str(ARTIFACTS / "agenticops-behavior.json"),
        )
        report["fixtures"] = "passed"
        private_retrieval(report)
        policy = load(POLICY)
        if policy["schema_version"] != 1 or set(policy["required_suites"]) != REQUIRED:
            raise DeliveryError("Invalid evaluation policy.")
        if policy["state"] == "pending" or candidate_path is None or not candidate_path.is_file():
            if mode == "release":
                raise DeliveryError("Mandatory evaluations are unavailable. Release is blocked.")
            print("Development fixtures passed. Mandatory evaluation remains unavailable.")
            return
        if mode == "release" and any(
            suite.get("kind") != "final" for suite in policy["suites"].values()
        ):
            raise DeliveryError("Provisional baselines cannot promote a final release.")
        if policy["state"] != "active":
            raise DeliveryError("Unknown baseline state.")
        failures = compare(policy, load(candidate_path), source)
        report.update(
            mandatory="regressed" if failures else "passed",
            baseline_version=policy["baseline_version"],
            failures=failures,
        )
        if failures:
            raise DeliveryError("Evaluation regressions block promotion.")
    finally:
        write_report(REPORT, report)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("nightly", "development", "release"))
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args()
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    try:
        evaluate(args.mode, args.candidate)
    except (DeliveryError, OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(
            str(exc) if isinstance(exc, DeliveryError) else type(exc).__name__
        ) from None


if __name__ == "__main__":
    main()
