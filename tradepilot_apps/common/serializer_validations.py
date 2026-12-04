import functools
from collections.abc import Mapping
from typing import Any, Callable

from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.utils import Utils


class SerializerValidations:
    """Controller decorator: validates query string plus body with `serializer`, then exposes the
    typed dataclass as `request.params`. Controllers never read `request.data` directly."""

    def __init__(self, serializer: Any) -> None:
        self.serializer = serializer

    def validate(self, func: Callable[..., Response]) -> Callable[..., Response]:
        @functools.wraps(func)
        def validator(*args: Any, **kwargs: Any) -> Response:
            request = next(argument for argument in args if isinstance(argument, Request))
            serializer = self.serializer(data=self._input_data(request))
            outcome = Utils().validator(serializer=serializer)
            if outcome is not True:
                return outcome
            request.params = serializer.create(serializer.validated_data)
            if request.method == "GET":
                request.params.present_url = request.build_absolute_uri()
            request.params.user_id = getattr(request.user, "user_id", None)
            return func(*args, **kwargs)

        return validator

    @staticmethod
    def _input_data(request: Request) -> Any:
        """GET and DELETE take their parameters from the address, POST and PUT from the body, never both: so a write
        (with any text it carries) never sits in an access log. Multi-valued form fields keep only their last value."""
        if request.method in ("GET", "HEAD", "DELETE"):
            return Utils.get_query_params(request)
        body = request.data
        if not isinstance(body, Mapping):
            return body
        body_data = body.dict() if hasattr(body, "dict") else dict(body)
        return body_data
