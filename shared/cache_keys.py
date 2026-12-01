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
) -> str:
    """Key for cached evidence and scorer output.

    The user id isolates tenants. Idea, profile and rubric versions invalidate the entry when
    any of them changes. Parts are hashed with a separator that identifiers cannot contain, so
    two different tuples can never produce the same key.
    """
    parts = [
        user_id,
        idea_id,
        str(idea_version),
        str(profile_version),
        rubrics_version,
        evidence_provider,
    ]
    digest = hashlib.sha256("\x1f".join(parts).encode()).hexdigest()
    return f"ideaxis:{KEY_VERSION}:scoring:{digest}"
