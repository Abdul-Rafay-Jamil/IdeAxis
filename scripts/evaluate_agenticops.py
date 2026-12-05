"""Run offline evaluation suites, compare drift and assemble a fail-closed summary."""

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from services.verdict.replay import load_bundle, replay
from shared.drift import DEFAULTS, METRICS, compare
from shared.report_files import publish, read_json
from shared.schemas.drift import (
    Baseline,
    DriftReport,
    EvaluationSummary,
    Metric,
    Observations,
    SuiteSummary,
    Threshold,
)

ROOT = Path(__file__).resolve().parents[1]


def drift_exit(report: DriftReport, final: bool = False) -> int:
    if report.state in ("degraded", "shifted"):
        return 1
    if report.state == "evaluation_failed":
        return 2
    if final and (
        report.baseline_kind != "final_approved"
        or report.state != "stable"
        or set(report.findings) != set(METRICS[report.identity.cohort])
        or any(
            finding.state != "stable" or finding.threshold != DEFAULTS[metric]
            for metric, finding in report.findings.items()
        )
    ):
        return 1
    return 0


def verify_replays(files: list[Path]) -> SuiteSummary:
    if not files:
        return SuiteSummary(state="unavailable")
    if len(files) > 20:
        raise ValueError("replay suite accepts up to 20 explicitly selected bundles")
    failures = 0
    for file in files:
        try:
            bundle = load_bundle(read_json(file))
            if bundle.record.source != "recorded":
                raise ValueError("recorded execution required")
            result = replay(bundle)
            if result != replay(bundle):
                raise ValueError("replay mismatch")
        except (OSError, ValueError):
            failures += 1
    return SuiteSummary(
        state="failed" if failures else "passed", passed=len(files) - failures, failed=failures
    )


def evaluate_all(
    output: Path,
    replays: list[Path],
    drift_paths: list[Path],
    final: bool,
    retrieval_options: list[str] | None,
) -> int:
    behavior_path = output.parent / "agenticops-behavior.json"
    behavior_path.unlink(missing_ok=True)
    behavior_code = command("scripts.eval_agenticops", "--output", str(behavior_path))
    behavior = SuiteSummary(state="passed" if behavior_code == 0 else "failed")
    if behavior_path.is_file():
        data = json.loads(read_json(behavior_path))
        behavior = SuiteSummary(
            state=behavior.state,
            passed=data["metrics"]["passed"],
            failed=data["metrics"]["failed"],
        )
    drift_paths = list(drift_paths)
    retrieval = SuiteSummary(state="unavailable")
    failures: list[int] = [behavior_code]
    if retrieval_options is not None:
        retrieval_dir = output.parent / "kb"
        for name in ("retrieval", "corpus"):
            (retrieval_dir / f"{name}.json").unlink(missing_ok=True)
        code = command(
            "services.kb.drift_eval", "--reports", str(retrieval_dir), *retrieval_options
        )
        failures.append(2 if code not in (0, 1, 4) else int(code == 1))
        if (retrieval_dir / "retrieval.json").is_file():
            drift_paths.append(retrieval_dir / "corpus.json")
            retrieval_report = DriftReport.model_validate_json(
                read_json(retrieval_dir / "retrieval.json")
            )
            strict_code = drift_exit(retrieval_report, final)
            retrieval.state = (
                "failed"
                if code == 1 or strict_code
                else "passed"
                if retrieval_report.state == "stable"
                else "unavailable"
            )
            failures.append(strict_code)
    replay_result = verify_replays(replays)
    drift_reports = [DriftReport.model_validate_json(read_json(path)) for path in drift_paths]
    drift_codes = [drift_exit(report, final) for report in drift_reports]
    drift = SuiteSummary(
        state=(
            "failed"
            if any(drift_codes)
            else "passed"
            if drift_reports and all(report.state == "stable" for report in drift_reports)
            else "unavailable"
        )
    )
    failures.extend(drift_codes)
    suites = (behavior, retrieval, replay_result, drift)
    state: Literal["passed", "failed", "unavailable"] = (
        "failed" if any(suite.state == "failed" for suite in suites) or any(failures) else "passed"
    )
    if final:
        # This command has no human-heldout verdict/model approval adapter. A real release
        # continues to use the separately reviewed mandatory release gate.
        state = "unavailable" if state == "passed" else state
    elif state == "passed" and any(suite.state == "unavailable" for suite in suites):
        state = "unavailable"
    publish(
        output,
        EvaluationSummary(
            measured_at=datetime.now(UTC),
            mode="final" if final else "development",
            state=state,
            behavior=behavior,
            retrieval=retrieval,
            replay=replay_result,
            drift=drift,
        ),
    )
    return 2 if 2 in failures else int(state == "failed" or final)


def command(module: str, *args: str) -> int:
    try:
        result = subprocess.run(
            [sys.executable, "-m", module, *args],
            cwd=ROOT,
            env={**os.environ, "HF_HUB_OFFLINE": "1"},
            timeout=210,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 2
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    behavior = modes.add_parser("behavior")
    behavior.add_argument("--output", type=Path, required=True)
    retrieval = modes.add_parser("retrieval")
    retrieval.add_argument("--reports", type=Path, required=True)
    retrieval.add_argument("--baselines", type=Path, required=True)
    retrieval.add_argument("--queries", type=Path, required=True)
    retrieval.add_argument("--thresholds", type=Path)
    replay_mode = modes.add_parser("replay")
    replay_mode.add_argument("--bundle", action="append", type=Path, required=True)
    replay_mode.add_argument("--output", type=Path, required=True)
    drift = modes.add_parser("drift")
    drift.add_argument("--current", type=Path, required=True)
    drift.add_argument("--baseline", type=Path)
    drift.add_argument("--thresholds", type=Path)
    drift.add_argument("--output", type=Path, required=True)
    drift.add_argument("--final", action="store_true")
    workflow = modes.add_parser("workflow")
    workflow.add_argument("--cohort-digest", required=True)
    workflow.add_argument("--days", type=int, default=7)
    workflow.add_argument("--baseline", type=Path)
    workflow.add_argument("--output", type=Path, required=True)
    all_modes = modes.add_parser("all")
    all_modes.add_argument("--output", type=Path, required=True)
    all_modes.add_argument("--final", action="store_true")
    all_modes.add_argument("--bundle", action="append", type=Path, default=[])
    all_modes.add_argument("--drift", action="append", type=Path, default=[])
    all_modes.add_argument("--queries", type=Path)
    all_modes.add_argument("--baselines", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "behavior":
            return command("scripts.eval_agenticops", "--output", str(args.output.resolve()))
        if args.mode == "retrieval":
            options = ["--thresholds", str(args.thresholds.resolve())] if args.thresholds else []
            return command(
                "services.kb.drift_eval",
                "--reports",
                str(args.reports.resolve()),
                "--baselines",
                str(args.baselines.resolve()),
                "--queries",
                str(args.queries.resolve()),
                *options,
            )
        if args.mode == "replay":
            summary = verify_replays(args.bundle)
            publish(args.output, summary)
            return int(summary.state != "passed")
        if args.mode == "all":
            retrieval_options: list[str] | None = None
            if bool(args.queries) != bool(args.baselines):
                raise ValueError("queries and baselines must be supplied together")
            if args.queries:
                retrieval_options = [
                    "--queries",
                    str(args.queries.resolve()),
                    "--baselines",
                    str(args.baselines.resolve()),
                ]
            return evaluate_all(
                args.output.resolve(), args.bundle, args.drift, args.final, retrieval_options
            )
        baseline = Baseline.model_validate_json(read_json(args.baseline)) if args.baseline else None
        if args.mode == "workflow":
            from services.profile.evaluation import report_workflow

            if not 1 <= args.days <= 30:
                raise ValueError("invalid observation window")
            report_workflow(args.output, baseline, args.cohort_digest, args.days)
            return drift_exit(DriftReport.model_validate_json(read_json(args.output)))
        current = Observations.model_validate_json(read_json(args.current))
        thresholds = (
            TypeAdapter(dict[Metric, Threshold]).validate_json(read_json(args.thresholds))
            if args.thresholds
            else None
        )
        report = compare(current, baseline, thresholds)
        publish(args.output, report)
        return drift_exit(report, args.final)
    except Exception:
        print(
            "Evaluation unavailable. Check local inputs, configuration and report storage.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
