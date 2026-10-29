from rest_framework.response import Response

from tradepilot_apps.common.exceptions.responses import build_error_response


def api_exception_handler(exc: Exception, context: dict) -> Response:
    """DRF `EXCEPTION_HANDLER`: errors raised outside a view (auth, permissions, throttling,
    parsing) use the same envelope and status mapping as errors raised inside one."""
    return build_error_response(exc)
