"""Compare two explicit scoring configurations on reconciled human-labelled cases."""

import argparse
import json
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from services.verdict.engine import evaluate
from services.verdict.rules import VerdictSettings
from shared.schemas.common import Contract, Count, Identifier, Probability, Text, V1Contract
from shared.schemas.verdict import Decision, VerdictRequest

CaseKind = Literal["clear_go", "clear_pivot", "clear_no_go", "borderline", "thin_evidence"]


class HumanLabel(Contract):
    reviewer: Identifier
    decision: Decision


class CalibrationCase(Contract):
    case_id: Identifier
    kind: CaseKind
    inputs: VerdictRequest
    labels: Annotated[list[HumanLabel], Field(min_length=1)]
    reconciled_decision: Decision
    reconciled_by: Annotated[list[Identifier], Field(min_length=1)]
    reconciliation_note: Text

    @model_validator(mode="after")
    def reviewers_are_unique(self) -> Self:
        if len({label.reviewer for label in self.labels}) != len(self.labels):
            raise ValueError("record one independent label per reviewer")
        if len(set(self.reconciled_by)) != len(self.reconciled_by):
            raise ValueError("reconciliation authors must be unique")
        return self


class CalibrationSet(V1Contract):
    dataset_id: Identifier
    split: Literal["tuning", "holdout"]
    cases: Annotated[list[CalibrationCase], Field(min_length=1)]

    @model_validator(mode="after")
    def case_ids_are_unique(self) -> Self:
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("calibration case ids must be unique")
        return self


class Metrics(Contract):
    configuration_id: Identifier
    confusion_matrix: dict[Decision, dict[Decision, Count]]
    accuracy: Probability
    false_go_count: Count
    human_no_go_count: Count
    false_go_rate: Probability | None


def measure(dataset: CalibrationSet, settings: VerdictSettings, config_id: Identifier) -> Metrics:
    matrix = {human: dict.fromkeys(Decision, 0) for human in Decision}
    for case in dataset.cases:
        decision = evaluate(case.inputs, settings).verdict
        matrix[case.reconciled_decision][decision] += 1

    human_no_go = sum(matrix[Decision.NO_GO].values())
    false_go = matrix[Decision.NO_GO][Decision.GO]
    return Metrics(
        configuration_id=config_id,
        confusion_matrix=matrix,
        accuracy=sum(matrix[decision][decision] for decision in Decision) / len(dataset.cases),
        false_go_count=false_go,
        human_no_go_count=human_no_go,
        false_go_rate=false_go / human_no_go if human_no_go else None,
    )


def load_rules(path: Path) -> VerdictSettings:
    values = json.loads(path.read_text(encoding="utf-8"))
    required = {
        "go_threshold",
        "no_threshold",
        "confidence_threshold",
        "floor",
        "weights",
        "weights_version",
    }
    if not isinstance(values, dict) or set(values) != required:
        raise ValueError(f"scoring configuration must contain exactly {sorted(required)}")
    return VerdictSettings.model_validate(values)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    dataset = CalibrationSet.model_validate_json(args.labels.read_bytes())
    before = measure(dataset, load_rules(args.baseline), args.baseline.stem)
    after = measure(dataset, load_rules(args.candidate), args.candidate.stem)
    report = {
        "schema_version": 1,
        "dataset_id": dataset.dataset_id,
        "split": dataset.split,
        "cases_by_kind": {
            kind: sum(case.kind == kind for case in dataset.cases)
            for kind in sorted({case.kind for case in dataset.cases})
        },
        "before": before.model_dump(mode="json"),
        "after": after.model_dump(mode="json"),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
