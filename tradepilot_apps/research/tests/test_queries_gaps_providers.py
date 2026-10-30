from datetime import datetime, timezone

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.evidence.tests.factories import make_claim
from tradepilot_apps.research.models import (
    ProviderCallLog, ProviderConfig, ResearchGap, ResearchQuestion, ResearchRun, SourceQuery,
)

AT = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)


class ResearchTestCase(EvidenceTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.run_ = ResearchRun.objects.create(company=cls.company, objective="o", max_source_queries=5, requested_by=cls.sales)
        cls.question = ResearchQuestion.objects.create(run=cls.run_, text="Is it a retailer?", agent_type="BUSINESS_MODEL")


class SourceQueryTests(ResearchTestCase):
    @property
    def fields(self) -> dict:
        return {"question": self.question, "source_type": "OFFICIAL_COMPANY", "selection_reason": "Own site states the model",
                "query_text": "example co about us"}

    def make(self, **fields) -> SourceQuery:
        return SourceQuery.objects.create(**{**self.fields, **fields})

    def test_defaults_leave_the_result_unknown(self) -> None:
        query = self.make()
        self.assertEqual((query.outcome, query.result_count), ("PENDING", 0))
        for column in ("provider", "error_code", "duration_ms", "executed_at"):
            self.assertIsNone(getattr(query, column), column)
        self.assertIsNotNone(query.updated_at)

    def test_a_query_that_ran_needs_a_time_but_a_pending_one_does_not(self) -> None:
        for outcome in QueryOutcome.values:
            if outcome == "PENDING":
                self.make(outcome=outcome)
                continue
            with self.subTest(outcome=outcome):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    self.make(outcome=outcome)
                self.make(outcome=outcome, executed_at=AT)

    def test_counts_cannot_be_negative(self) -> None:
        for column in ("result_count", "duration_ms"):
            with self.subTest(column=column), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(**{column: -1})

    def test_a_blank_error_code_is_stored_as_null(self) -> None:
        self.assertIsNone(self.make(error_code="  ").error_code)

    def test_the_source_type_and_outcome_are_restricted_to_the_enums(self) -> None:
        for field, bad in (("source_type", "AI"), ("outcome", "MAYBE"), ("provider", "OTHERS")):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SourceQuery(**{**self.fields, "executed_at": AT, field: bad}).full_clean()

    def test_queries_belong_to_a_question_that_cannot_be_deleted_from_under_them(self) -> None:
        self.make()
        with self.assertRaises(Exception), transaction.atomic():
            self.question.delete()


class ResearchGapTests(ResearchTestCase):
    def make(self, **fields) -> ResearchGap:
        return ResearchGap.objects.create(**{
            "company": self.company, "field_definition": self.model_field, "description": "Business model unknown",
            "reason": "UNKNOWN", **fields})

    def test_defaults(self) -> None:
        gap = self.make()
        self.assertEqual((gap.status, gap.recommended_research), ("OPEN", ""))
        self.assertIsNone(gap.run)
        self.assertIsNone(gap.resolved_by_claim)

    def test_one_open_gap_per_company_field_and_reason(self) -> None:
        self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(description="again")
        self.make(reason="AMBIGUOUS")
        self.make(field_definition=self.status_field)
        self.make(company=Company.create("Other Co", self.admin.pk))

    def test_a_general_gap_without_a_field_is_unique_too(self) -> None:
        self.make(field_definition=None)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(field_definition=None, description="again")
        self.make(field_definition=None, reason="RESTRICTED")

    def test_a_closed_gap_does_not_block_a_new_open_one(self) -> None:
        for status in ("RESOLVED", "WONT_RESOLVE"):
            self.make(status=status)
            self.make(status=status, field_definition=None)
        self.make()
        self.make(field_definition=None)

    def test_a_claim_may_close_a_resolved_gap_only(self) -> None:
        claim = make_claim(self.company, self.model_field, "Retailer")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ResearchGap.objects.filter(pk=self.make().pk).update(resolved_by_claim=claim)
        gap = self.make(reason="AMBIGUOUS", status="RESOLVED", resolved_by_claim=claim)
        self.assertEqual(gap.resolved_by_claim, claim)

    def test_the_closing_claim_must_be_about_the_same_company_and_field(self) -> None:
        other_company = Company.create("Other Co", self.admin.pk)
        for claim in (make_claim(other_company, self.model_field, "x"), make_claim(self.company, self.status_field, "x")):
            with self.subTest(claim=claim.pk), self.assertRaises(BusinessRuleError):
                self.make(status="RESOLVED", resolved_by_claim=claim)
        general = self.make(field_definition=None, status="RESOLVED", resolved_by_claim=make_claim(self.company, self.status_field, "x"))
        self.assertIsNotNone(general.pk)  # a general gap may be closed by a claim about any field

    def test_clean_reports_the_same_rule_as_a_form_error(self) -> None:
        claim = make_claim(self.company, self.status_field, "x")
        gap = ResearchGap(company=self.company, field_definition=self.model_field, reason="UNKNOWN", status="RESOLVED",
                          description="d", resolved_by_claim=claim)
        with self.assertRaises(ValidationError):
            gap.clean()

    def test_the_reason_and_status_are_restricted(self) -> None:
        for field, bad in (("reason", "BORED"), ("status", "DONE")):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ResearchGap(company=self.company, description="d", **{"reason": "UNKNOWN", field: bad}).full_clean()

    def test_a_gap_can_name_the_run_that_found_it(self) -> None:
        gap = self.make(run=self.run_)
        self.assertEqual(list(self.run_.gaps.all()), [gap])


class ProviderConfigTests(ResearchTestCase):
    def test_everything_ships_off_and_unverified(self) -> None:
        config = ProviderConfig.objects.create(provider_code="APOLLO")
        self.assertEqual((config.is_enabled, config.access_verified, config.license_notes), (False, False, ""))
        for column in ("access_verified_at", "rate_limit_per_minute", "terms_url"):
            self.assertIsNone(getattr(config, column), column)

    def test_there_is_no_column_that_could_hold_a_key(self) -> None:
        names = {field.name for field in ProviderConfig._meta.get_fields()}
        self.assertFalse({name for name in names if any(word in name for word in ("key", "secret", "token", "password"))})

    def test_a_provider_has_one_row(self) -> None:
        ProviderConfig.objects.create(provider_code="GLEIF")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProviderConfig.objects.create(provider_code="GLEIF")

    def test_verifying_access_stamps_the_time_and_unverifying_clears_it(self) -> None:
        config = ProviderConfig.objects.create(provider_code="APOLLO")
        config.access_verified = True
        config.save()
        self.assertIsNotNone(config.access_verified_at)
        stamped = config.access_verified_at
        config.save()
        self.assertEqual(config.access_verified_at, stamped)  # saving again does not move it
        config.access_verified = False
        config.save()
        self.assertIsNone(config.access_verified_at)

    def test_the_database_refuses_verified_without_a_time(self) -> None:
        config = ProviderConfig.objects.create(provider_code="APOLLO")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProviderConfig.objects.filter(pk=config.pk).update(access_verified=True)

    def test_the_rate_limit_must_be_at_least_one(self) -> None:
        ProviderConfig.objects.create(provider_code="APOLLO", rate_limit_per_minute=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProviderConfig.objects.create(provider_code="GLEIF", rate_limit_per_minute=0)

    def test_a_blank_terms_url_is_stored_as_null(self) -> None:
        self.assertIsNone(ProviderConfig.objects.create(provider_code="APOLLO", terms_url="").terms_url)

    def test_no_provider_rows_exist_until_someone_adds_them(self) -> None:
        self.assertEqual(ProviderConfig.objects.count(), 0)


class ProviderCallLogTests(ResearchTestCase):
    def make(self, **fields) -> ProviderCallLog:
        return ProviderCallLog.objects.create(**{
            "provider_code": "GLEIF", "endpoint_name": "lei-records", "outcome": "FOUND", "duration_ms": 120, **fields})

    def test_a_call_may_or_may_not_belong_to_a_question(self) -> None:
        self.assertIsNone(self.make().research_question)
        call = self.make(research_question=self.question)
        self.assertEqual(list(self.question.provider_calls.all()), [call])

    def test_the_summary_defaults_to_empty_and_the_time_is_recorded(self) -> None:
        call = self.make()
        self.assertEqual(call.request_summary, "")
        self.assertIsNotNone(call.created_at)

    def test_the_duration_cannot_be_negative_and_is_required(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(duration_ms=-1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(duration_ms=None)

    def test_the_http_status_must_look_like_one(self) -> None:
        self.make(status_code=200)
        self.make(status_code=None)
        for bad in (99, 600):
            with self.subTest(code=bad), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(status_code=bad)

    def test_the_outcome_is_restricted_to_the_enum(self) -> None:
        with self.assertRaises(ValidationError):
            ProviderCallLog(provider_code="GLEIF", endpoint_name="e", outcome="FINE", duration_ms=1).full_clean()


class ResearchAdminTests(ResearchTestCase):
    def test_logs_and_queries_are_read_only(self) -> None:
        SourceQuery.objects.create(question=self.question, source_type="OFFICIAL_COMPANY", selection_reason="r", query_text="q")
        ProviderCallLog.objects.create(provider_code="GLEIF", endpoint_name="e", outcome="FOUND", duration_ms=1)
        self.client.force_login(self.admin)
        for model in ("sourcequery", "providercalllog"):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:research_{model}_changelist")).status_code, 200)
                self.assertEqual(self.client.get(reverse(f"admin:research_{model}_add")).status_code, 403)

    def test_gaps_and_provider_flags_are_editable_but_never_deletable(self) -> None:
        gap = ResearchGap.objects.create(company=self.company, description="d", reason="UNKNOWN")
        config = ProviderConfig.objects.create(provider_code="APOLLO")
        self.client.force_login(self.admin)
        for name, obj in (("researchgap", gap), ("providerconfig", config)):
            with self.subTest(model=name):
                self.assertEqual(self.client.get(reverse(f"admin:research_{name}_change", args=[obj.pk])).status_code, 200)
                self.assertEqual(self.client.get(reverse(f"admin:research_{name}_delete", args=[obj.pk])).status_code, 403)

    def test_the_provider_form_has_no_field_for_a_key(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin:research_providerconfig_add"))
        names = set(response.context["adminform"].form.fields)
        self.assertEqual(names, {"provider_code", "is_enabled", "access_verified", "rate_limit_per_minute", "license_notes", "terms_url"})

    def test_ticking_verified_in_the_admin_stamps_the_time(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:research_providerconfig_add"), {
            "provider_code": "GLEIF", "access_verified": "on", "license_notes": "Open data"})
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(ProviderConfig.objects.get().access_verified_at)
