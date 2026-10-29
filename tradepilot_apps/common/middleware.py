import re
import uuid
from typing import Callable

from django.http import HttpRequest, HttpResponse

from tradepilot.constants import Constants
from tradepilot_apps.common.request_context import request_id_var

SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class RequestIdMiddleware:
    """Gives each request a correlation id: the caller's `X-Request-ID` if it looks safe,
    otherwise a new one. The id is added to log lines and echoed in the response header."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        incoming = request.headers.get(Constants.request_id_header, "")
        request_id = incoming if SAFE_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        request.request_id = request_id
        token = request_id_var.set(request_id)
        try:
            response = self.get_response(request)
        finally:
            request_id_var.reset(token)
        response[Constants.request_id_header] = request_id
        return response
