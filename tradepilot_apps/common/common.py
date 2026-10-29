import functools
import logging
from typing import Any, Callable

from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions.responses import build_error_response
from tradepilot_apps.common.utils import Utils

logger = logging.getLogger(__name__)


class Common:
    def __init__(self, response_handler: Any = None) -> None:
        self.response_handler = response_handler

    def exception_handler(self, func: Callable[..., Response]) -> Callable[..., Response]:
        """Decorator for view methods: maps every exception to the error envelope and, when a
        response serializer is given, checks that successful responses match it."""

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Response:
            try:
                response = func(*args, **kwargs)
            except Exception as error:
                return build_error_response(error)
            return self._check_response(response)

        return wrapper

    def _check_response(self, response: Response) -> Response:
        if self.response_handler is None or response.status_code >= status.HTTP_400_BAD_REQUEST:
            return response
        serializer = self.response_handler(data=response.data)
        if serializer.is_valid():
            return response
        logger.error("Response did not match %s, invalid fields: %s", self.response_handler.__name__, list(serializer.errors))
        return Response(
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            data=Utils.error_response_data(message=Constants.server_error, error=[Constants.server_error]),
        )
