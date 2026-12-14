import hashlib
from collections.abc import Mapping

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle


class MethodAwareThrottle(SimpleRateThrottle):
    """A call with a verb the route does not accept is answered 405 and is not counted, so a wrong verb cannot use up the allowance."""

    def allow_request(self, request: Request, view) -> bool:
        if request.method not in getattr(view, "allowed_methods", [request.method]):
            return True
        return super().allow_request(request, view)


class LoginIpThrottle(MethodAwareThrottle):
    """Limits login attempts from one address."""

    scope = "login_ip"

    def get_cache_key(self, request: Request, view) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginEmailThrottle(MethodAwareThrottle):
    """Limits login attempts against one account, whichever address they come from.
    The email is hashed so it is not kept in the cache in the clear."""

    scope = "login_email"

    def get_cache_key(self, request: Request, view) -> str | None:
        body = request.data
        email = str(body.get("email", "")).strip().lower() if isinstance(body, Mapping) else ""
        if not email:
            return None
        digest = hashlib.sha256(email.encode("utf-8")).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": digest}


class PasswordChangeThrottle(MethodAwareThrottle):
    """Limits password change attempts per signed-in user, so a stolen access token cannot be used
    to guess the current password."""

    scope = "password_change"

    def get_cache_key(self, request: Request, view) -> str | None:
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class RegisterThrottle(MethodAwareThrottle):
    """Limits registrations from one address, so the pending-approval list cannot be flooded."""

    scope = "register_ip"

    def get_cache_key(self, request: Request, view) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class AdminLoginIpThrottle(LoginIpThrottle):
    """Limits sign-in attempts at the admin site from one address."""

    scope = "admin_login_ip"


class AdminLoginAccountThrottle(MethodAwareThrottle):
    """Limits sign-in attempts at the admin site against one account (the form field is called `username` but holds
    the email). Hashed, like the API's per-account throttle."""

    scope = "admin_login_account"

    def get_cache_key(self, request, view) -> str | None:
        email = request.POST.get("username", "").strip().lower()
        if not email:
            return None
        return self.cache_format % {"scope": self.scope, "ident": hashlib.sha256(email.encode("utf-8")).hexdigest()}


class ForgotPasswordIpThrottle(LoginIpThrottle):
    """Limits reset-link requests from one address, so the endpoint cannot be used to flood mailboxes."""

    scope = "password_forgot_ip"


class ForgotPasswordEmailThrottle(LoginEmailThrottle):
    """Limits reset-link requests for one address, whichever address they come from (hashed, like the sign-in one)."""

    scope = "password_forgot_email"


class ResetPasswordIpThrottle(LoginIpThrottle):
    """Limits attempts to use a reset link from one address."""

    scope = "password_reset_ip"
