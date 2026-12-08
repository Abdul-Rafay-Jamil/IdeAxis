import json
from pathlib import Path

import pytest

from scripts.calibrate_verdict import run, select_rules, summarize
from scripts.evaluate_verdicts import (
    CalibrationCase,
    CalibrationSet,
    HumanLabel,
    load_rules,
    measure,
)
from services.verdict.rules import VerdictSettings
from shared.schemas.ideas import Goal
from shared.schemas.verdict import Decision, VerdictRequest


def test_calibration_measures_false_go_and_candidate_changes(
    request_data: VerdictRequest, rules: VerdictSettings, tmp_path: Path
) -> None:
    case = CalibrationCase(
        case_id="synthetic_test",
        kind="clear_no_go",
        inputs=request_data,
        labels=[HumanLabel(reviewer="fixture", decision=Decision.NO_GO)],
        reconciled_decision=Decision.NO_GO,
        reconciled_by=["fixture"],
        reconciliation_note="Synthetic utility test only.",
    )
    dataset = CalibrationSet(dataset_id="test", split="tuning", cases=[case])
    config = tmp_path / "candidate.json"
    score_fields = {
        "go_threshold",
        "no_threshold",
        "confidence_threshold",
        "floor",
        "weights",
        "weights_version",
    }
    config.write_text(
        json.dumps(
            rules.model_dump(mode="json", include=score_fields)
            | {"go_threshold": 80, "no_threshold": 75}
        ),
        encoding="utf-8",
    )
    before = measure(dataset, rules, "baseline")
    after = measure(dataset, load_rules(config), config.stem)
    assert before.confusion_matrix[Decision.NO_GO][Decision.GO] == 1
    assert before.false_go_count == before.human_no_go_count == before.false_go_rate == 1
    assert after.confusion_matrix[Decision.NO_GO][Decision.NO_GO] == 1 and after.accuracy == 1
    assert after.false_go_rate == 0
    no_denominator = dataset.model_copy(
        update={
            "cases": [case.model_copy(update={"reconciled_decision": Decision.GO})],
        }
    )
    assert measure(no_denominator, rules, "baseline").false_go_rate is None
    selected = select_rules(dataset, rules)
    assert selected.weights == rules.weights
    assert selected.confidence_threshold == rules.confidence_threshold
    assert measure(dataset, selected, "selected").false_go_count <= before.false_go_count
    with pytest.raises(ValueError, match="only the tuning split"):
        select_rules(dataset.model_copy(update={"split": "holdout"}), rules)
    assert summarize(after)["per_class"]["NO-GO"]["recall"] == 1

    config.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="scoring configuration"):
        load_rules(config)


def test_missing_golden_inputs_never_produce_a_calibrated_config(rules: VerdictSettings) -> None:
    result = run(Path("eval/golden/labels.json"), None, rules)
    assert result["state"] == "unavailable"
    assert result["coverage"] == {"tuning": 0, "holdout": 0}
    assert result["selected_rules"] is None and "splits" not in result


def test_calibration_refuses_mixed_recorded_cohorts(
    request_data: VerdictRequest, rules: VerdictSettings, tmp_path: Path
) -> None:
    labels_path = Path("eval/golden/labels.json")
    cases = json.loads(labels_path.read_bytes())["cases"][:2]
    model = "m10-pretrained:qwen@revision"
    rows = []
    for i, case in enumerate(cases):
        request = request_data.model_copy(
            update={
                "run_id": f"recording-{i}",
                "profile": request_data.profile.model_copy(update={"goal": Goal(case["goal"])}),
                "scores": [
                    score.model_copy(update={"model": model}) for score in request_data.scores
                ],
            }
        )
        rows.append(
            json.dumps(
                {
                    "case_id": case["case_id"],
                    "request": request.model_dump(mode="json"),
                    "cohort": {
                        "model": model,
                        "prompt": f"m10-prompt@v{i + 2}",
                        "rubric": request.rubrics_version,
                        "workflow": "validate@v1-a",
                    },
                }
            )
        )
    inputs = tmp_path / "requests.jsonl"
    inputs.write_text("\n".join(rows), encoding="utf-8")
    with pytest.raises(ValueError, match="one scoring cohort"):
        run(labels_path, inputs, rules)
