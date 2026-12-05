"""The evaluation runner must fail closed and retain useful sanitized output."""

import json
import subprocess
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any
from xml.etree import ElementTree

import pytest

from scripts import eval_agenticops


@pytest.mark.parametrize(("mode", "expected_exit"), [("pass", 0), ("fail", 1), ("broken", 2)])
def test_evaluation_exit_codes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    expected_exit: int,
) -> None:
    def runner(command: list[str], **kwargs: Any) -> CompletedProcess[bytes]:
        assert "IDEAXIS_PROFILE_DATABASE_URL" not in kwargs["env"]
        xml_path = Path(command[command.index("--junitxml") + 1])
        if mode == "broken":
            return CompletedProcess(command, 2)
        root = ElementTree.Element("testsuite")
        for case_id, expected in eval_agenticops.CASES.items():
            case = ElementTree.SubElement(
                root, "testcase", name=f"test_agenticops_behavior[{case_id}]"
            )
            properties = ElementTree.SubElement(case, "properties")
            actual = expected
            if case_id == "invalid_json" and mode == "fail":
                actual = {"error": "accepted", "attempts": 1}
                ElementTree.SubElement(
                    case, "failure"
                ).text = "sensitive diagnostic deliberately omitted"
            ElementTree.SubElement(
                properties,
                "property",
                name="agenticops_outcome",
                value=json.dumps(actual),
            )
        ElementTree.ElementTree(root).write(xml_path)
        return CompletedProcess(command, int(mode == "fail"))

    monkeypatch.setenv("IDEAXIS_PROFILE_DATABASE_URL", "test secret")
    monkeypatch.setattr(subprocess, "run", runner)
    output = tmp_path / "report.json"
    assert eval_agenticops.run_suite(output) == expected_exit
    raw = output.read_text()
    assert "sensitive diagnostic" not in raw and "test secret" not in raw
    report = json.loads(raw)
    assert report["evidence_kind"] == "synthetic_behavior" and report["metrics"]["total"] == len(
        eval_agenticops.CASES
    )
    if mode == "fail":
        assert report["cases"][0]["failure_category"] == "unexpected_outcome"
        assert report["cases"][0]["actual"] == {"error": "accepted", "attempts": 1}
    if mode == "broken":
        assert report["runner_error"] and report["metrics"]["failed"] == len(eval_agenticops.CASES)
