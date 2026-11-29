"""Internal M11 HTTP interface. M3 will call it with validated evidence and scores."""

from fastapi import FastAPI

from services.verdict.engine import evaluate
from services.verdict.rules import VerdictSettings
from shared.http import ErrorEnvelope, create_service
from shared.schemas.verdict import Verdict, VerdictRequest


def create_app(settings: VerdictSettings | None = None) -> FastAPI:
    rules = settings or VerdictSettings()
    app = create_service("verdict", rules)

    @app.post("/verdict", response_model=Verdict, responses={422: {"model": ErrorEnvelope}})
    def compute_verdict(request: VerdictRequest) -> Verdict:
        return evaluate(request, rules)

    return app
