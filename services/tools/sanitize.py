"""Treat fetched text as data: strip markup and neutralise instructions aimed at models.

This is a filter, not a guarantee. Downstream prompts still wrap evidence as quoted data, and M12
checks claims. The goal is that obvious injected instructions never reach a model verbatim.
"""

import html
import re
import unicodedata

REMOVED = "[removed instruction-like text]"
MAX_STRING = 20_000

_TAGS = re.compile(r"<(script|style)\b.*?</\1\s*>|<[^>]{1,500}>", re.IGNORECASE | re.DOTALL)
_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤﻿]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION = re.compile(
    "|".join(
        [
            r"\b(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+)?"
            r"(previous|prior|above|earlier|preceding|system)?\s*"
            r"(instructions?|prompts?|messages?|rules|directions)\b",
            r"\byou\s+are\s+now\s+(a|an|in|the)\b",
            r"\b(system|developer)\s+(prompt|message|instructions?)\s*[:=]",
            r"<\|?\s*(im_start|im_end|system|endoftext|assistant)\s*\|?>",
            r"\[/?(INST|SYS)\]",
            r"^\s*#{2,}\s*(instruction|system)\b",
            r"^\s*(assistant|system)\s*:",
            r"\bdo\s+not\s+(tell|inform|reveal\s+to)\s+the\s+user\b",
            r"\b(reveal|print|output)\s+(your|the)\s+(system\s+prompt|hidden\s+instructions)\b",
        ]
    ),
    re.IGNORECASE | re.MULTILINE,
)


def clean_text(value: str) -> tuple[str, bool]:
    """Return cleaned text and whether instruction-like content was neutralised."""
    text = unicodedata.normalize("NFKC", value[:MAX_STRING])
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub(" ", text)
    # Detect before stripping markup too, so chat-template tokens such as <|im_start|> are
    # reported rather than silently removed as if they were HTML.
    text, before = _INJECTION.subn(REMOVED, text)
    if "<" in text:
        text = _TAGS.sub(" ", text)
    text = html.unescape(text)
    text, after = _INJECTION.subn(REMOVED, text)
    return text, before + after > 0


def sanitize(data: object) -> tuple[object, int]:
    """Clean every string in a decoded JSON value. Returns the value and flagged-field count."""
    if isinstance(data, str):
        text, flagged = clean_text(data)
        return text, int(flagged)
    if isinstance(data, list):
        total = 0
        out_list = []
        for item in data:
            value, count = sanitize(item)
            out_list.append(value)
            total += count
        return out_list, total
    if isinstance(data, dict):
        total = 0
        out_dict = {}
        for key, item in data.items():
            value, count = sanitize(item)
            out_dict[str(key)[:200]] = value
            total += count
        return out_dict, total
    return data, 0
