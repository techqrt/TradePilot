import logging
import math

from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import IntegrityError
from django.db.models import ProtectedError, RestrictedError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, Throttled
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.activity_log.context import current_request
from tradepilot_apps.common.exceptions.errors import AppError, ValidationErrors
from tradepilot_apps.common.utils import Utils

logger = logging.getLogger(__name__)

API_ERROR_MESSAGES = {
    status.HTTP_401_UNAUTHORIZED: Constants.auth_error,
    status.HTTP_403_FORBIDDEN: Constants.forbidden_access,
    status.HTTP_404_NOT_FOUND: Constants.not_found,
    status.HTTP_405_METHOD_NOT_ALLOWED: Constants.method_not_allowed,
    status.HTTP_429_TOO_MANY_REQUESTS: Constants.throttled,
    status.HTTP_400_BAD_REQUEST: Constants.validation_error,
}


def build_error_response(error: Exception) -> Response:
    """Single place that turns any exception into the error envelope with the right status.

    Only messages we wrote ourselves reach the client. Anything unexpected is logged with its
    traceback and answered with a generic message.
    """
    if isinstance(error, ValidationErrors):
        return _respond(error, error.status_code, error.message, error.errors)
    if isinstance(error, AppError):
        return _respond(error, error.status_code, error.message, [error.message])
    if isinstance(error, APIException):
        return _respond_api_exception(error)
    if isinstance(error, (Http404, ObjectDoesNotExist)):
        return _respond(error, status.HTTP_404_NOT_FOUND, Constants.not_found, [Constants.not_found])
    if isinstance(error, DjangoPermissionDenied):
        return _respond(error, status.HTTP_403_FORBIDDEN, Constants.forbidden_access, [Constants.forbidden_access])
    if isinstance(error, (ProtectedError, RestrictedError)):
        return _respond(error, status.HTTP_409_CONFLICT, Constants.delete_blocked, [Constants.delete_blocked])
    if isinstance(error, IntegrityError):
        return _respond(error, status.HTTP_409_CONFLICT, Constants.integrity_error, [Constants.integrity_error])
    return _respond_unexpected(error)


def _respond(error: Exception, status_code: int, message: str, details: list) -> Response:
    log = logger.info if status_code == status.HTTP_404_NOT_FOUND else logger.warning
    if status_code == status.HTTP_403_FORBIDDEN:
        log("%s -> %s for user_id=%s", type(error).__name__, status_code, _signed_in_user_id())  # who was refused
    else:
        log("%s -> %s", type(error).__name__, status_code)
    return Response(status=status_code, data=Utils.error_response_data(message=message, error=details))


def _signed_in_user_id() -> int | None:
    """The person whose request is being refused, for the permission-denial log line (an id, never a name or email)."""
    user = getattr(current_request.get(), "user", None)
    return user.pk if user is not None and user.is_authenticated else None


def _respond_api_exception(error: APIException) -> Response:
    message = API_ERROR_MESSAGES.get(error.status_code, str(error.default_detail))
    detail = error.detail
    details = [detail] if isinstance(detail, dict) else list(detail) if isinstance(detail, list) else [detail]
    response = _respond(error, error.status_code, message, details)
    auth_header = getattr(error, "auth_header", None)
    if not auth_header and error.status_code == status.HTTP_401_UNAUTHORIZED:
        auth_header = 'Bearer realm="api"'
    if auth_header:
        response["WWW-Authenticate"] = auth_header
    if isinstance(error, Throttled) and error.wait is not None:
        response["Retry-After"] = str(math.ceil(error.wait))
    return response


def _respond_unexpected(error: Exception) -> Response:
    logger.error("Unhandled %s", type(error).__name__, exc_info=error)
    return Response(
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        data=Utils.error_response_data(
            message=Constants.server_error,
            error=[Utils.env_exception_handler(message=str(error))],
        ),
    )
