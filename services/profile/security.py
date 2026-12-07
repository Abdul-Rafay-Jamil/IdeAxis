"""Password hashing (Argon2id) and signed access tokens (HS256 JWT)."""

import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher as Argon2
from argon2.exceptions import InvalidHashError, VerificationError

ISSUER = "ideaxis"


class PasswordHasher:
    """Hash with Argon2id. Plaintext passwords are never stored, logged or returned."""

    def __init__(self, *, time_cost: int = 3, memory_cost_kib: int = 65536) -> None:
        self._argon = Argon2(time_cost=time_cost, memory_cost=memory_cost_kib, parallelism=1)
        # Verified when an account does not exist so login timing does not reveal registration.
        self._dummy = self._argon.hash(secrets.token_urlsafe(16))

    def hash(self, password: str) -> str:
        return self._argon.hash(password)

    def verify(self, password_hash: str, password: str) -> bool:
        try:
            return self._argon.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False

    def verify_missing(self, password: str) -> None:
        self.verify(self._dummy, password)


class TokenService:
    def __init__(
        self,
        secret: str,
        ttl_seconds: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if len(secret) < 32:
            raise ValueError("the token secret must contain at least 32 characters")
        self._secret = secret
        self.ttl_seconds = ttl_seconds
        self._clock = clock

    def issue(self, user_id: str) -> str:
        now = self._clock()
        claims = {
            "iss": ISSUER,
            "sub": user_id,
            "iat": now,
            "exp": now + timedelta(seconds=self.ttl_seconds),
            "jti": secrets.token_hex(8),
        }
        return jwt.encode(claims, self._secret, algorithm="HS256")

    def verify(self, token: str) -> str | None:
        """Return the user id for a valid, unexpired token, otherwise None."""
        identity = self.identity(token)
        return identity[0] if identity else None

    def identity(self, token: str) -> tuple[str, datetime] | None:
        try:
            claims = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                issuer=ISSUER,
                options={"require": ["exp", "iat", "sub", "iss"]},
            )
        except jwt.PyJWTError:
            return None
        subject = claims.get("sub")
        expiry = claims.get("exp")
        if isinstance(subject, str) and isinstance(expiry, int):
            return subject, datetime.fromtimestamp(expiry, UTC)
        return None
