import json
import logging
from unittest import skipIf

from django.apps import apps
from django.conf import settings
from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve

from tradepilot_apps.common.middleware import RequestIdMiddleware
from tradepilot_apps.common.models import (
    AgentType,
    ComplianceStatus,
    EvidenceBackedModel,
    EvidenceScope,
    FieldModule,
    ScoreDimension,
    SoftDeleteModel,
    SourceType,
    TimestampedModel,
    VerificationStatus,
)
from tradepilot_apps.common.request_context import RequestIdFilter, request_id_var


class EnumTests(SimpleTestCase):
    def test_exactly_the_five_statuses_with_display_labels(self) -> None:
        self.assertEqual(
            {value: label for value, label in VerificationStatus.choices},
            {
                "VERIFIED": "VERIFIED",
                "USER_PROVIDED": "USER PROVIDED",
                "INFERRED": "INFERRED",
                "UNVERIFIED": "UNVERIFIED",
                "CONFLICTING": "CONFLICTING",
            },
        )

    def test_counts_match_the_handover(self) -> None:
        self.assertEqual(len(FieldModule), 15)
        self.assertEqual(len(AgentType), 15)
        self.assertEqual(len(ScoreDimension), 11)
        self.assertEqual(len(SourceType), 12 + 4)
        self.assertEqual(len(ComplianceStatus), 4)
        self.assertEqual(len(EvidenceScope), 3)

    def test_ai_is_never_a_source_type_or_status(self) -> None:
        for enum in (SourceType, VerificationStatus):
            self.assertFalse([name for name in enum.names if "AI" in name.split("_") or "LLM" in name.split("_")])


class AbstractBaseTests(SimpleTestCase):
    def test_bases_are_abstract(self) -> None:
        for base in (TimestampedModel, SoftDeleteModel, EvidenceBackedModel):
            self.assertTrue(base._meta.abstract)

    def test_evidence_backed_defaults_never_look_like_a_fact(self) -> None:
        status_field = EvidenceBackedModel._meta.get_field("verification_status")
        self.assertEqual(status_field.default, VerificationStatus.UNVERIFIED)
        self.assertTrue(EvidenceBackedModel._meta.get_field("confidence").null)
        self.assertTrue(EvidenceBackedModel._meta.get_field("last_verified_at").null)

    def test_confidence_range_constraint_is_templated_per_subclass(self) -> None:
        [constraint] = EvidenceBackedModel._meta.constraints
        self.assertEqual(constraint.name, "%(app_label)s_%(class)s_confidence_range")

    def test_timestamped_model_adds_both_date_columns(self) -> None:
        names = {field.name for field in TimestampedModel._meta.get_fields()}
        self.assertEqual(names, {"created_at", "updated_at"})
        self.assertTrue(TimestampedModel._meta.get_field("created_at").auto_now_add)
        self.assertTrue(TimestampedModel._meta.get_field("updated_at").auto_now)

    def test_every_project_table_has_created_at_and_updated_at(self) -> None:
        # Vacuous until the first model exists (S2); from then on it fails for any table without them.
        missing = []
        for model in apps.get_models():
            if model._meta.auto_created or not model.__module__.startswith("tradepilot_apps"):
                continue
            columns = {field.name for field in model._meta.concrete_fields}
            if not {"created_at", "updated_at"} <= columns:
                missing.append(model._meta.label)
        self.assertEqual(missing, [], "every table must have created_at and updated_at")


class RequestIdTests(SimpleTestCase):
    factory = RequestFactory()

    def run_middleware(self, **headers: str):
        seen: dict = {}

        def get_response(request):
            seen["during"] = request_id_var.get()
            from django.http import HttpResponse

            return HttpResponse("ok")

        response = RequestIdMiddleware(get_response)(self.factory.get("/", **headers))
        return response, seen

    def test_safe_incoming_id_is_kept_and_echoed(self) -> None:
        response, seen = self.run_middleware(HTTP_X_REQUEST_ID="trace-12345678")
        self.assertEqual(response["X-Request-ID"], "trace-12345678")
        self.assertEqual(seen["during"], "trace-12345678")

    def test_unsafe_or_missing_id_is_replaced(self) -> None:
        for headers in ({"HTTP_X_REQUEST_ID": "bad id <script>"}, {}):
            with self.subTest(headers=headers):
                response, _ = self.run_middleware(**headers)
                self.assertRegex(response["X-Request-ID"], r"^[0-9a-f]{32}$")

    def test_id_is_cleared_after_the_request_and_added_to_log_records(self) -> None:
        self.run_middleware(HTTP_X_REQUEST_ID="trace-12345678")
        self.assertEqual(request_id_var.get(), "-")
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", None, None)
        token = request_id_var.set("abc-12345678")
        try:
            RequestIdFilter().filter(record)
        finally:
            request_id_var.reset(token)
        self.assertEqual(record.request_id, "abc-12345678")


class WiringTests(SimpleTestCase):
    def test_every_app_is_installed(self) -> None:
        labels = {config.label for config in apps.get_app_configs()}
        expected = {
            "common", "accounts", "companies", "dictionary", "evidence", "intake",
            "research", "events", "tanshu", "scoring", "notes_actions", "activity_log",
        }
        self.assertTrue(expected <= labels)

    def test_docs_routes_exist(self) -> None:
        self.assertEqual(resolve("/api/schema/").url_name, "schema")

    @skipIf(settings.DEBUG, "docs are intentionally open when DEBUG is on")
    def test_docs_require_login_when_not_debug_and_use_the_error_envelope(self) -> None:
        response = self.client.get("/api/schema/?format=json")
        self.assertEqual(response.status_code, 401)
        body = json.loads(response.content)
        self.assertFalse(body["status"])
        self.assertEqual(body["message"], "Authentication Error")
        self.assertTrue(response["X-Request-ID"])
        self.assertIn("WWW-Authenticate", response)

    def test_unknown_api_v1_route_is_404(self) -> None:
        self.assertEqual(self.client.get("/api/v1/nothing-here/").status_code, 404)


class DisallowedHostLoggingTests(SimpleTestCase):
    def test_a_bad_host_header_adds_no_traceback_logger(self) -> None:
        from django.conf import settings
        config = settings.LOGGING["loggers"]["django.security.DisallowedHost"]
        self.assertEqual((config["handlers"], config["propagate"]), ([], False))
