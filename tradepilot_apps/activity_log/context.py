from contextvars import ContextVar

from django.http import HttpRequest

# The request being served, so a model signal can say who did it and from where. Unset outside a request
# (management commands, background jobs): nothing is logged there.
current_request: ContextVar[HttpRequest | None] = ContextVar("activity_request", default=None)
