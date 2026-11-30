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


class ProfileRequired(DomainError):
    status = 409
    code = "profile_required"
