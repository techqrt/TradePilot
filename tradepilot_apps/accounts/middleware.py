import logging
import math
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse
from django.urls import reverse

from tradepilot_apps.accounts.throttles import AdminLoginAccountThrottle, AdminLoginIpThrottle

logger = logging.getLogger(__name__)


class AdminLoginThrottleMiddleware:
    """The admin site signs people in with the same passwords as the API, so it gets the same brake on guessing:
    a limit per address and a limit per account, counted on every attempt to sign in (looking at the form is free).
    A throttled attempt is refused before the password is checked, so even the right password waits."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.method == "POST" and request.path == reverse("admin:login"):
            waits = []
            for throttle in (AdminLoginIpThrottle(), AdminLoginAccountThrottle()):
                if not throttle.allow_request(request, None):
                    waits.append(throttle.wait() or 60)
            if waits:
                logger.warning("Admin sign-in throttled for address %s", request.META.get("REMOTE_ADDR", "?"))
                response = HttpResponse("Too many sign-in attempts. Try again later.", status=429, content_type="text/plain")
                response["Retry-After"] = str(math.ceil(max(waits)))
                return response
        return self.get_response(request)
