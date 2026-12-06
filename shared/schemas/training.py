"""M10t training and evaluation examples for the scoring model.

One example is one dimension call: the exact ``ModelScoreRequest`` M10 would receive and the
target ``ModelJudgment``. Export renders the request with M10's own prompt template, so the
fine-tuned model is trained on the format it is served with.

Label provenance is explicit and cannot be upgraded silently:
- ``teacher_draft``: written by a hosted teacher model. Never described as checked.
- ``human_checked``: a named person read the draft against the evidence and accepted or
  corrected it. Only a filled review sheet can produce this (see ``scripts/m10t_dataset.py``).
- ``human_written``: a named person wrote the label from scratch.
- ``ai_reviewed``: an AI reviewer replaced the teacher judgment. This is never a hand check.
"""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from shared.inference_checks import check_judgment
from shared.schemas.common import Identifier, Text, V1Contract, VersionTag
from shared.schemas.inference import ModelJudgment, ModelScoreRequest

LabelOrigin = Literal["teacher_draft", "human_checked", "human_written", "ai_reviewed"]
ReviewDecision = Literal["accepted", "corrected", "rejected"]
# "dev" is the validation split. "test" is held out from training and checkpoint selection.
Split = Literal["train", "dev", "test"]
# How the REQUEST was built, so coverage of hard cases can be counted. It is set by whoever
# assembles the request (for example one retrieved item is "weak", a supporting plus a
# contradicting card is "conflicting"); it is not a label and never changes the target.
Situation = Literal[
    "strong_evidence", "weak_evidence", "conflicting_evidence", "no_evidence",
    "poisoned_evidence", "impossible_scope", "unsafe_idea",
]  # fmt: skip


class Teacher(V1Contract):
    provider: Identifier
    model: Annotated[str, Field(min_length=1, max_length=200)]
    prompt_version: VersionTag
    generated_at: AwareDatetime


class HumanCheck(V1Contract):
    reviewer: Identifier  # a developer's handle, never a roll number
    checked_at: AwareDatetime
    decision: ReviewDecision
    note: Annotated[str, Field(max_length=600)] = ""


class AiReview(V1Contract):
    reviewer: Identifier
    reviewed_at: AwareDatetime
    method: VersionTag


class TrainingExample(V1Contract):
    example_id: Identifier
    idea_id: Identifier  # splits and golden-set exclusion are by idea, never by example
    request: ModelScoreRequest
    target: ModelJudgment
    # Additive (schema stays 1). The prompt the target was written for; absent means v2.
    prompt_version: VersionTag = "m10-prompt@v2"
    origin: LabelOrigin
    teacher: Teacher | None = None
    human_check: HumanCheck | None = None
    ai_review: AiReview | None = None
    split: Split | None = None
    situations: Annotated[list[Situation], Field(max_length=4)] = []  # additive, optional
    notes: Annotated[list[Text], Field(max_length=5)] = []

    @model_validator(mode="after")
    def check_provenance_and_target(self) -> Self:
        if self.origin == "ai_reviewed" and (
            self.ai_review is None
            or self.teacher is None
            or (self.human_check is not None and self.human_check.decision != "rejected")
        ):
            raise ValueError("ai_reviewed requires AI and original teacher provenance only")
        if self.origin == "teacher_draft" and self.ai_review is not None:
            raise ValueError("an AI replacement cannot be marked as an original teacher draft")
        if self.origin == "teacher_draft":
            if self.teacher is None:
                raise ValueError("a teacher draft must name its teacher model")
            if self.human_check is not None and self.human_check.decision != "rejected":
                raise ValueError("an accepted or corrected draft must have origin human_checked")
        if self.origin == "human_checked" and (
            self.human_check is None or self.human_check.decision == "rejected"
        ):
            raise ValueError("human_checked needs an accepting or correcting human check")
        if self.origin == "human_written" and self.human_check is None:
            raise ValueError("human_written needs the author recorded as a human check")
        problems = check_judgment(
            self.target, self.request, allow_profile_basis=self.prompt_version == "m10-prompt@v3"
        )
        if problems:
            raise ValueError("target fails the M10 output checks: " + "; ".join(problems))
        return self

    @property
    def usable(self) -> bool:
        return self.human_check is None or self.human_check.decision != "rejected"
