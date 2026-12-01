"""Internal M11 HTTP interface. M3 will call it with validated evidence and scores."""

from fastapi import Depends, FastAPI

from services.verdict.engine import evaluate
from services.verdict.rules import VerdictSettings
from shared.http import ErrorEnvelope, create_service
from shared.internal import require_internal_token
from shared.schemas.verdict import Verdict, VerdictRequest


def create_app(settings: VerdictSettings | None = None) -> FastAPI:
    rules = settings or VerdictSettings()
    app = create_service("verdict", rules)

    token = rules.internal_token

    @app.post(
        "/verdict",
        response_model=Verdict,
        dependencies=[Depends(require_internal_token(token.get_secret_value()))] if token else [],
        responses={
            422: {"model": ErrorEnvelope},
            **({401: {"model": ErrorEnvelope}} if token else {}),
        },
    )
    def compute_verdict(request: VerdictRequest) -> Verdict:
        return evaluate(request, rules)

    return app
