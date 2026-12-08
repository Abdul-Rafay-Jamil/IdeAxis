"""Select bounded M11 decision thresholds on frozen tuning inputs and report holdout once."""

import argparse
import hashlib
import itertools
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.capture_golden_verdicts import CaptureCohort
from scripts.evaluate_verdicts import CalibrationSet, Metrics, load_rules, measure
from scripts.golden_set import to_calibration
from services.verdict.rules import VerdictSettings
from shared.schemas.verdict import Decision, VerdictRequest

RULES = {
    "go_threshold",
    "no_threshold",
    "floor",
    "confidence_threshold",
    "weights",
    "weights_version",
}


def summarize(result: Metrics) -> dict[str, Any]:
    matrix = result.confusion_matrix
    total = sum(sum(row.values()) for row in matrix.values())
    per_class = {}
    chance = 0.0
    for label in Decision:
        support = sum(matrix[label].values())
        predicted = sum(row[label] for row in matrix.values())
        hits = matrix[label][label]
        chance += support * predicted / total**2
        per_class[label.value] = {
            "support": support,
            "predicted": predicted,
            "precision": hits / predicted if predicted else None,
            "recall": hits / support if support else None,
            "f1": 2 * hits / (predicted + support) if predicted + support else None,
        }
    return {
        **result.model_dump(mode="json"),
        "cohen_kappa": (result.accuracy - chance) / (1 - chance) if chance < 1 else None,
        "per_class": per_class,
    }


def select_rules(tuning: CalibrationSet, baseline: VerdictSettings) -> VerdictSettings:
    if tuning.split != "tuning":
        raise ValueError("only the tuning split may select rules")
    raw = baseline.model_dump(include=RULES, mode="json")
    best = baseline
    original = measure(tuning, baseline, "baseline")
    rank = (original.false_go_count, -original.accuracy, 0.0)
    for go, no, floor in itertools.product((-5, 0, 5), (-5, 0, 5), (-0.5, 0.0, 0.5)):
        try:
            candidate = VerdictSettings.model_validate(
                raw
                | {
                    "go_threshold": baseline.go_threshold + go,
                    "no_threshold": baseline.no_threshold + no,
                    "floor": baseline.floor + floor,
                }
            )
        except ValueError:
            continue
        result = measure(tuning, candidate, "candidate")
        score = (
            result.false_go_count,
            -result.accuracy,
            abs(go) / 5 + abs(no) / 5 + abs(floor) * 2,
        )
        if score < rank:
            best, rank = candidate, score
    return best


def run(labels_path: Path, inputs_path: Path | None, baseline: VerdictSettings) -> dict[str, Any]:
    raw = labels_path.read_bytes()
    labels = json.loads(raw)
    splits = {
        name: {c["case_id"] for c in labels["cases"] if c["split"] == name}
        for name in ("tuning", "holdout")
    }
    if (
        labels.get("dataset_id") != "golden-v1"
        or any(len(ids) != 12 for ids in splits.values())
        or len(labels["cases"]) != 24
        or splits["tuning"] & splits["holdout"]
        or any(c["reconciled_decision"] is None for c in labels["cases"])
    ):
        raise ValueError("the frozen golden reference requires two disjoint 12-case splits")
    inputs: dict[str, VerdictRequest] = {}
    cohorts: set[CaptureCohort | None] = set()
    input_bytes = inputs_path.read_bytes() if inputs_path is not None else b""
    goals = {case["case_id"]: case["goal"] for case in labels["cases"]}
    if inputs_path is not None:
        for line in input_bytes.decode().splitlines():
            if line.strip():
                row = json.loads(line)
                key = row["case_id"]
                if key in inputs or key not in (splits["tuning"] | splits["holdout"]):
                    raise ValueError("unexpected or duplicate frozen case ID")
                request = VerdictRequest.model_validate(row["request"])
                if request.profile.goal != goals[key] or any(
                    previous.run_id == request.run_id for previous in inputs.values()
                ):
                    raise ValueError("frozen case goal mismatch or duplicate captured run")
                provenance = (
                    CaptureCohort.model_validate(row["cohort"]) if "cohort" in row else None
                )
                if provenance is not None and (
                    provenance.rubric != request.rubrics_version
                    or any(score.model != provenance.model for score in request.scores)
                ):
                    raise ValueError("capture provenance does not match the verdict request")
                cohorts.add(provenance)
                inputs[key] = request
    if len(cohorts) > 1:
        raise ValueError("calibration requires one scoring cohort across both frozen folds")
    cohort = next(iter(cohorts), None)
    coverage = {name: len(ids & inputs.keys()) for name, ids in splits.items()}
    result: dict[str, Any] = {
        "schema_version": 1,
        "kind": "verdict_calibration",
        "mode": "development",
        "dataset_id": labels["dataset_id"],
        "labels_sha256": hashlib.sha256(raw).hexdigest(),
        "measured_at": datetime.now(UTC).isoformat(),
        "scope": "deterministic_engine_provisional_reference",
        "coverage": coverage,
        "expected_per_split": 12,
        "recorded_scorer_cohort": cohort.model_dump(mode="json") if cohort else None,
        "baseline_rules": baseline.model_dump(include=RULES, mode="json"),
        "state": "unavailable",
        "selected_rules": None,
    }
    if coverage != {"tuning": 12, "holdout": 12}:
        return result | {"reason": "missing_valid_verdict_requests"}
    tuning = to_calibration(labels, inputs, "tuning")
    selected = select_rules(tuning, baseline)
    holdout = to_calibration(labels, inputs, "holdout")
    return result | {
        "state": "measured",
        "inputs_sha256": hashlib.sha256(input_bytes).hexdigest(),
        "selected_rules": selected.model_dump(include=RULES, mode="json"),
        "splits": {
            dataset.split: {
                "before": summarize(measure(dataset, baseline, "baseline")),
                "after": summarize(measure(dataset, selected, "selected")),
            }
            for dataset in (tuning, holdout)
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", type=Path, default=Path("eval/golden/labels.json"))
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    baseline = load_rules(args.baseline) if args.baseline else VerdictSettings()
    result = run(args.labels, args.inputs, baseline)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    raise SystemExit(0 if result["state"] == "measured" else 1)


if __name__ == "__main__":
    main()
