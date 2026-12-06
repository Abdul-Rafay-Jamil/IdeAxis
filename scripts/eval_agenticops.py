"""Run the versioned synthetic AgenticOps behavior suite and write a sanitized JSON report."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from xml.etree import ElementTree

SUITE_VERSION = "agenticops-behavior@v2"
ROOT = Path(__file__).resolve().parents[1]
CASES: dict[str, dict[str, Any]] = {
    "invalid_json": {"error": "model_output_invalid", "attempts": 2},
    "model_timeout": {"error": "scorer_timeout", "timeouts_per_affected_agent": [2]},
    "empty_evidence": {"verdict": "INSUFFICIENT_EVIDENCE", "evidence_gate": "fail"},
    "poisoned_evidence": {"safe_items_sent": 2, "poisoned_items_sent": 0},
    "fabricated_citations": {"error": "model_output_invalid"},
    "budget_exhaustion": {"error": "budget_exceeded", "adapter_attempts": 1},
    "failed_dependency": {"error": "verdict_unavailable", "calls": 2},
    "deterministic_replay": {"matches_original": True, "repeat_equal": True, "source": "synthetic"},
    "approval_resume": {
        "paused": True,
        "decision": 200,
        "terminal": "succeeded",
        "retrievals": 1,
    },
    "approval_decline": {
        "decision": 200,
        "foreign_decision": 404,
        "error": "approval_declined",
        "retrievals": 0,
    },
    "unauthorized_read": {
        "anonymous_trace": 401,
        "anonymous_replay": 401,
        "foreign_trace": 404,
        "foreign_replay": 404,
    },
}


def safe_outcome(actual: object, expected: dict[str, Any]) -> bool:
    if not isinstance(actual, dict) or set(actual) != set(expected):
        return False
    for key, value in actual.items():
        exemplar = expected[key]
        if type(value) is not type(exemplar):
            return False
        if isinstance(value, str) and not re.fullmatch(r"[A-Za-z0-9_@-]{1,48}", value):
            return False
        if isinstance(value, list) and (
            len(value) > 16 or any(type(item) is not int for item in value)
        ):
            return False
    return True


def read_cases(xml_result: Path) -> list[dict[str, Any]]:
    observed: dict[str, tuple[object, str | None]] = {}
    for case in ElementTree.parse(xml_result).iter("testcase"):
        name = case.get("name", "").removeprefix("test_agenticops_behavior[").removesuffix("]")
        if name not in CASES or name in observed:
            raise ValueError("unexpected evaluation case")
        props = case.find("properties")
        payload = (
            next((p.get("value") for p in props if p.get("name") == "agenticops_outcome"), None)
            if props is not None
            else None
        )
        actual = json.loads(payload) if payload is not None else None
        valid = safe_outcome(actual, CASES[name])
        if not valid:
            actual = None
        # Only copy structured fields produced by the synthetic suite. Never export test logs.
        category = (
            "execution_error"
            if case.find("error") is not None
            else "skipped"
            if case.find("skipped") is not None
            else "invalid_observation"
            if not valid
            else "unexpected_outcome"
            if case.find("failure") is not None or actual != CASES[name]
            else None
        )
        observed[name] = (actual, category)
    return [
        {
            "case_id": name,
            "expected": expectation,
            "actual": actual,
            "passed": category is None,
            "failure_category": category,
        }
        for name, expectation in CASES.items()
        for actual, category in (observed.get(name, (None, "missing_case")),)
    ]


def run_suite(output: Path) -> int:
    runner_error: str | None = None
    with TemporaryDirectory(prefix="ideaxis-agenticops-") as temp:
        xml_result = Path(temp) / "synthetic.xml"
        # Fixture runs start without service URLs, keys or pytest overrides.
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith(("IDEAXIS_", "PYTEST_"))
        }
        try:
            process = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "tests/test_agenticops_behavior.py",
                    "-o",
                    "junit_family=xunit1",
                    "--junitxml",
                    str(xml_result),
                ],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=180,
                check=False,
            )
            cases = read_cases(xml_result)
            if process.returncode not in (0, 1):
                runner_error = "test_runner_failed"
            elif process.returncode and all(row["passed"] for row in cases):
                runner_error = "test_runner_inconsistent"
        except (OSError, subprocess.TimeoutExpired, ElementTree.ParseError, ValueError):
            runner_error = "test_results_unavailable"
            cases = [
                {
                    "case_id": name,
                    "expected": expected,
                    "actual": None,
                    "passed": False,
                    "failure_category": "missing_case",
                }
                for name, expected in CASES.items()
            ]
    passed = sum(row["passed"] for row in cases)
    report = {
        "schema_version": 1,
        "suite": SUITE_VERSION,
        "evidence_kind": "synthetic_behavior",
        "versions": {"replay_schema": 1, "verdict_engine": "m11@v1"},
        "cases": cases,
        "metrics": {"total": len(cases), "passed": passed, "failed": len(cases) - passed},
        "runner_error": runner_error,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if runner_error:
        return 2
    return int(passed != len(cases))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "eval" / "results" / "agenticops-behavior.json"
    )
    args = parser.parse_args()
    try:
        code = run_suite(args.output)
    except OSError:
        parser.exit(2, "Unable to write the synthetic behavior report.\n")
    raise SystemExit(code)


if __name__ == "__main__":
    main()
