"""Validate's single pre-dispatch clarification exchange."""

from typing import Annotated

from pydantic import StringConstraints

from shared.schemas.common import Contract, ShortText

AnswerText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=512)]


class ClarificationQuestion(Contract):
    question: ShortText


class ClarificationAnswer(Contract):
    answer: AnswerText
