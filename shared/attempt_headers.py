"""Carry only typed, bounded attempt telemetry on authenticated internal errors."""

from collections.abc import Mapping

from pydantic import ValidationError

from shared.schemas.runs import AttemptReports, DownstreamAttempt

ATTEMPT_HEADER = "X-IdeAxis-Attempts"


def attempt_headers(attempts: list[DownstreamAttempt]) -> dict[str, str]:
    if not attempts:
        return {}
    return {ATTEMPT_HEADER: AttemptReports(attempts=attempts).model_dump_json(exclude_none=True)}


def reported_attempts(headers: Mapping[str, str]) -> list[DownstreamAttempt]:
    value = headers.get(ATTEMPT_HEADER)
    if not value or len(value) > 8192:
        return []
    try:
        return AttemptReports.model_validate_json(value).attempts
    except ValidationError:
        return []
