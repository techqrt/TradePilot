import dataclasses
from unittest import mock

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.test import SimpleTestCase
from rest_framework import serializers, status
from rest_framework.exceptions import NotAuthenticated, PermissionDenied, Throttled
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from tradepilot.config import configurations
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import (
    BusinessRuleError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ProviderUnavailableError,
    ValidationErrors,
)
from tradepilot_apps.common.exceptions.responses import build_error_response

RESPONSES_LOGGER = "tradepilot_apps.common.exceptions.responses"


class StatusMappingTests(SimpleTestCase):
    def test_each_error_maps_to_its_status_and_envelope(self) -> None:
        cases = [
            (ValidationErrors(["bad input"]), 400),
            (BusinessRuleError("rule broken"), 409),
            (ConflictError("already exists"), 409),
            (NotFoundError("no such thing"), 404),
            (ForbiddenError("not yours"), 403),
            (ProviderUnavailableError("provider down"), 503),
            (NotAuthenticated(), 401),
            (PermissionDenied(), 403),
            (ObjectDoesNotExist(), 404),
            (IntegrityError("duplicate key value violates constraint x"), 409),
            (ProtectedError("protected", []), 409),
            (serializers.ValidationError({"name": ["required"]}), 400),
        ]
        for error, expected_status in cases:
            with self.subTest(error=type(error).__name__):
                response = build_error_response(error)
                self.assertEqual(response.status_code, expected_status)
                self.assertFalse(response.data["status"])
                self.assertIn("message", response.data)
                self.assertIsInstance(response.data["error"], list)

    def test_app_error_messages_reach_the_client(self) -> None:
        response = build_error_response(BusinessRuleError("DONE needs an outcome"))
        self.assertEqual(response.data["message"], "DONE needs an outcome")

    def test_integrity_error_text_is_not_leaked(self) -> None:
        response = build_error_response(IntegrityError('duplicate key value violates unique constraint "secret_name"'))
        self.assertNotIn("secret_name", str(response.data))

    def test_throttled_sets_retry_after(self) -> None:
        response = build_error_response(Throttled(wait=3.2))
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "4")


class UnexpectedErrorTests(SimpleTestCase):
    def setUp(self) -> None:
        debug_off = dataclasses.replace(configurations, debug=False)
        patcher = mock.patch("tradepilot_apps.common.utils.configurations", debug_off)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unexpected_error_is_logged_and_hidden_from_client(self) -> None:
        with self.assertLogs(RESPONSES_LOGGER, level="ERROR") as logged:
            try:
                raise RuntimeError("database password is hunter2")
            except RuntimeError as error:
                response = build_error_response(error)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("hunter2", str(response.data))
        self.assertEqual(response.data["message"], "Server Error")
        self.assertIn("Traceback", "\n".join(logged.output))

    def test_raw_text_is_shown_only_in_debug(self) -> None:
        debug_on = dataclasses.replace(configurations, debug=True)
        with mock.patch("tradepilot_apps.common.utils.configurations", debug_on):
            with self.assertLogs(RESPONSES_LOGGER, level="ERROR"):
                response = build_error_response(RuntimeError("visible in debug"))
        self.assertIn("visible in debug", str(response.data))

    def test_plain_value_error_is_not_treated_as_a_business_rule(self) -> None:
        with self.assertLogs(RESPONSES_LOGGER, level="ERROR"):
            response = build_error_response(ValueError("int() literal parse failure"))
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("literal", str(response.data))


class CommonDecoratorTests(SimpleTestCase):
    def test_decorator_returns_normal_responses_untouched(self) -> None:
        @Common().exception_handler
        def view() -> Response:
            return Response({"status": True}, status=status.HTTP_200_OK)

        self.assertEqual(view().status_code, 200)

    def test_decorator_maps_raised_errors(self) -> None:
        @Common().exception_handler
        def view() -> Response:
            raise NotFoundError("Company not found")

        response = view()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["message"], "Company not found")

    def test_decorator_keeps_function_name(self) -> None:
        @Common().exception_handler
        def create_extract() -> Response:
            return Response({})

        self.assertEqual(create_extract.__name__, "create_extract")

    def test_response_that_breaks_the_declared_shape_becomes_a_logged_500(self) -> None:
        class ResponseShape(serializers.Serializer):
            status = serializers.BooleanField()
            data = serializers.DictField()

        @Common(response_handler=ResponseShape).exception_handler
        def good() -> Response:
            return Response({"status": True, "data": {}})

        @Common(response_handler=ResponseShape).exception_handler
        def bad() -> Response:
            return Response({"status": True})

        self.assertEqual(good().status_code, 200)
        with self.assertLogs("tradepilot_apps.common.common", level="ERROR"):
            self.assertEqual(bad().status_code, 500)


class RaisingView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def get(self, request):
        raise Throttled(wait=10)


class DrfIntegrationTests(SimpleTestCase):
    def test_errors_raised_outside_our_decorator_use_the_envelope(self) -> None:
        request = APIRequestFactory().get("/anything/")
        with self.assertLogs(RESPONSES_LOGGER, level="WARNING"):
            response = RaisingView.as_view()(request)
        response.render()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data["message"], "Too many requests, please try again later")
        self.assertEqual(response["Retry-After"], "10")
