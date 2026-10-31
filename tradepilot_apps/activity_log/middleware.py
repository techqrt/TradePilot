from typing import Callable

from django.http import HttpRequest, HttpResponse

from tradepilot_apps.activity_log.context import current_request


class ActivityRequestMiddleware:
    """Makes the request available to the activity-log signals for the duration of the request. The user is read
    only when a row is written, because token authentication happens inside the view, after this runs."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        token = current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            current_request.reset(token)
