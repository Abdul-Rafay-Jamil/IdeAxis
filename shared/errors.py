"""Domain errors translated to the shared HTTP error envelope by M1."""


class DomainError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self) -> None:
        super().__init__(self.code)


class EmailTaken(DomainError):
    status = 409
    code = "email_taken"


class InvalidCredentials(DomainError):
    status = 401
    code = "invalid_credentials"


class Unauthenticated(DomainError):
    status = 401
    code = "unauthenticated"


class NotFound(DomainError):
    status = 404
    code = "not_found"


class IdempotencyConflict(DomainError):
    status = 409
    code = "idempotency_conflict"


class IdeaVersionConflict(DomainError):
    status = 409
    code = "idea_version_conflict"


class ApprovalConflict(DomainError):
    status = 409
    code = "approval_conflict"


class ChallengeConflict(DomainError):
    status = 409
    code = "challenge_conflict"


class ChallengeUnavailable(DomainError):
    status = 409
    code = "challenge_unavailable"


class ApprovalNotPending(DomainError):
    status = 409
    code = "approval_not_pending"


class ClarificationNotPending(DomainError):
    status = 409
    code = "clarification_not_pending"


class ProfileRequired(DomainError):
    status = 409
    code = "profile_required"


class UpstreamUnavailable(DomainError):
    status = 503
    code = "upstream_unavailable"


ERRORS_BY_CODE: dict[str, type[DomainError]] = {
    cls.code: cls
    for cls in (
        EmailTaken,
        InvalidCredentials,
        Unauthenticated,
        NotFound,
        IdempotencyConflict,
        IdeaVersionConflict,
        ApprovalConflict,
        ProfileRequired,
        ApprovalNotPending,
        ClarificationNotPending,
        ChallengeConflict,
        ChallengeUnavailable,
        UpstreamUnavailable,
    )
}
