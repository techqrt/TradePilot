from rest_framework import status


class AppError(Exception):
    """Base class for errors whose message is written by us and is safe to show a client."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ValidationErrors(AppError):
    """Input failed validation. `errors` is the list sent back under `error`."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, errors: list, message: str = "Validation Error") -> None:
        super().__init__(message)
        self.errors = errors


class BusinessRuleError(AppError):
    status_code = status.HTTP_409_CONFLICT


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND


class ForbiddenError(AppError):
    status_code = status.HTTP_403_FORBIDDEN


class ProviderUnavailableError(AppError):
    """An external provider failed. Callers record the outcome; they never invent data."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
