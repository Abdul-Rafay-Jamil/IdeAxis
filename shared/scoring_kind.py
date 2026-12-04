"""How a dimension score was produced, read from its ``model`` tag.

Tags are written by the producers and never chosen by a client:
``mock-scorer@v1`` (M3 fixtures) and ``m10-<kind>:<name>@<revision>`` (M10). The run notice is
derived from the tags actually recorded on the verdict, so it cannot drift from what ran.
"""

from collections.abc import Iterable
from typing import Literal

ScoringKind = Literal["mock", "fixture", "pretrained", "finetuned", "hosted", "unknown"]
_KINDS: tuple[ScoringKind, ...] = ("fixture", "pretrained", "finetuned", "hosted")

_DESCRIPTIONS: dict[ScoringKind, str] = {
    "mock": "mock scorers (deterministic fixtures, not model judgement)",
    "fixture": "M10 test fixtures (deterministic test output, not model inference)",
    "pretrained": "a pretrained language model that has not been fine-tuned for IdeAxis",
    "finetuned": "the IdeAxis fine-tuned scoring model",
    "hosted": "a hosted language model (fallback or comparison)",
    "unknown": "an unrecognised scorer",
}


def scoring_kind(tag: str) -> ScoringKind:
    if tag.startswith("mock-scorer@"):
        return "mock"
    for kind in _KINDS:
        if tag.startswith(f"m10-{kind}:"):
            return kind
    return "unknown"


def describe_scoring(tags: Iterable[str]) -> str:
    """A sentence naming every way the given scores were produced, most artificial first."""
    order: list[ScoringKind] = ["mock", "fixture", "unknown", "pretrained", "hosted", "finetuned"]
    kinds = {scoring_kind(tag) for tag in tags}
    if not kinds:
        return "No dimension could be scored, so no model judgement contributed to this verdict."
    names = "; ".join(_DESCRIPTIONS[k] for k in order if k in kinds)
    return f"The dimension scores came from {names}."
