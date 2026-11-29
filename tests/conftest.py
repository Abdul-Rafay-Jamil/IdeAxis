import json
from pathlib import Path

import pytest

from services.verdict.rules import VerdictSettings
from shared.schemas.verdict import VerdictRequest

WORKED_EXAMPLE = Path(__file__).parent / "fixtures" / "portfolio-verdict.json"


@pytest.fixture
def example_payload() -> dict[str, object]:
    payload: dict[str, object] = json.loads(WORKED_EXAMPLE.read_text(encoding="utf-8"))
    return payload


@pytest.fixture
def request_data(example_payload: dict[str, object]) -> VerdictRequest:
    return VerdictRequest.model_validate(example_payload)


@pytest.fixture
def rules() -> VerdictSettings:
    return VerdictSettings()
