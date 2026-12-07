"""Cache key construction shared by M2 (storage) and M3 (the only writer of scoring entries)."""

import hashlib

KEY_VERSION = "v1"


def scoring_cache_key(
    *,
    user_id: str,
    idea_id: str,
    idea_version: int,
    profile_version: int,
    rubrics_version: str,
    evidence_provider: str,
    scorer: str = "mock-scorer@v1",
    clarification: str | None = None,
) -> str:
    """Key for cached evidence and scorer output.

    The user id isolates tenants. Idea, profile and rubric versions, the evidence provider and
    the scorer identity (which model, which revision) invalidate the entry when any changes.
    Parts are hashed with a separator that identifiers cannot contain, so two different tuples
    can never produce the same key.
    """
    parts = [
        user_id,
        idea_id,
        str(idea_version),
        str(profile_version),
        rubrics_version,
        evidence_provider,
        scorer,
    ]
    if clarification is not None:
        parts.append(hashlib.sha256(clarification.encode()).hexdigest())
    digest = hashlib.sha256("\x1f".join(parts).encode()).hexdigest()
    return f"ideaxis:{KEY_VERSION}:scoring:{digest}"
