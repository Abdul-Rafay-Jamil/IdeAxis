"""Shared-secret authentication for internal service routes.

This is defence in depth. NetworkPolicy is the primary control over who can reach M2 and M3.
"""

import hmac
from collections.abc import Callable

from fastapi import Header

from shared.http import ApiError

HEADER = "X-Internal-Token"
MIN_LENGTH = 32


def require_internal_token(expected: str) -> Callable[[str | None], None]:
    """Return a FastAPI dependency that rejects requests without the shared token."""
    if len(expected) < MIN_LENGTH:
        raise ValueError("the internal token must contain at least 32 characters")
    digest = expected.encode()

    def check(x_internal_token: str | None = Header(default=None)) -> None:
        supplied = (x_internal_token or "").encode()
        if not hmac.compare_digest(supplied, digest):
            raise ApiError(401, "unauthenticated")

    return check
