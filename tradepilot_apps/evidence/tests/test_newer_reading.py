"""Researching again must not turn a reworded answer into a conflict (owner decision 2026-12-03)."""

from django.utils import timezone

from tradepilot_apps.common.models import ProviderCode, SourceType, VerificationStatus
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim, ProfileField, Source
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.models import ResearchRun, RunStatus
from tradepilot_apps.research.tests.helpers import ResearchTestCase


class NewerReadingTests(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.field = make_definition("company.business_model", owner_type="RESEARCH")

    def run_row(self) -> ResearchRun:
        now = timezone.now()
        return ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=5, requested_by=self.user,
                                          status=RunStatus.STOPPED_THRESHOLDS_MET, started_at=now, finished_at=now)

    def claim(self, value, url, provider=ProviderCode.LLM_WEB_SEARCH, run=None, source_type=SourceType.NEWS_PRESS, **extra):
        source = Source.objects.create(source_type=source_type, url=url, title="t", provider=provider)
        return EvidenceIntake.add_claim(company=self.company, definition=self.field, value=value, source_type=source_type, source=source,
                                        research_run=run, supporting_evidence=value, **extra)

    def state(self):
        row = ProfileField.objects.get(company=self.company, field_definition=self.field)
        return row.value, ConflictSet.objects.count()

    def test_a_later_runs_search_answer_replaces_the_earlier_one(self) -> None:
        first = self.claim("Sells through shops", "https://a.example/1", run=self.run_row())
        second = self.claim("Sells via retail partners", "https://b.example/2", run=self.run_row())
        first.refresh_from_db()
        self.assertEqual((self.state(), first.superseded_by_id), (("Sells via retail partners", 0), second.pk))

    def test_two_answers_within_one_run_still_disagree(self) -> None:
        run = self.run_row()
        self.claim("Retailer", "https://a.example/1", run=run)
        self.claim("Wholesaler", "https://b.example/2", run=run)
        self.assertEqual(self.state(), (None, 1))

    def test_a_search_answer_never_replaces_another_kind_of_source(self) -> None:
        self.claim("Retailer", "https://registry.example/1", provider=ProviderCode.GLEIF, source_type=SourceType.REGISTRY_GLEIF, run=self.run_row())
        self.claim("Wholesaler", "https://b.example/2", run=self.run_row())
        self.assertEqual(self.state(), (None, 1))

    def test_what_a_person_entered_is_never_replaced(self) -> None:
        EvidenceIntake.add_claim(company=self.company, definition=self.field, value="Retailer", source_type=SourceType.USER_ENTRY, entered_by=self.user)
        self.claim("Wholesaler", "https://b.example/2", run=self.run_row())
        self.assertEqual(self.state(), (None, 1))

    def test_a_persons_entry_that_cites_a_search_page_is_not_replaced(self) -> None:
        self.claim("Retailer", "https://a.example/1", run=self.run_row(), entered_by=self.user)
        self.claim("Wholesaler", "https://b.example/2", run=self.run_row())
        self.assertEqual(self.state(), (None, 1))

    def test_a_verified_claim_is_not_replaced(self) -> None:
        self.claim("Retailer", "https://a.example/1", run=self.run_row(), verification_status=VerificationStatus.VERIFIED, last_verified_at=timezone.now())
        self.claim("Wholesaler", "https://b.example/2", run=self.run_row())
        self.assertEqual(self.state(), (None, 1))

    def test_a_claim_already_in_conflict_waits_for_a_person(self) -> None:
        run = self.run_row()
        one = self.claim("Retailer", "https://a.example/1", run=run)
        self.claim("Wholesaler", "https://b.example/2", run=run)
        self.claim("Distributor", "https://c.example/3", run=self.run_row())
        one.refresh_from_db()
        self.assertIsNone(one.superseded_by_id)
        self.assertEqual(self.state(), (None, 1))

    def test_a_changed_page_replaces_what_the_same_page_said(self) -> None:
        page = {"provider": ProviderCode.WEBSITE_FETCH, "source_type": SourceType.OFFICIAL_COMPANY}
        self.claim("Retailer", "https://own.example/about", run=self.run_row(), **page)
        self.claim("Online retailer", "https://own.example/about", run=self.run_row(), **page)
        self.assertEqual(self.state(), ("Online retailer", 0))

    def test_two_different_pages_of_the_website_still_disagree(self) -> None:
        page = {"provider": ProviderCode.WEBSITE_FETCH, "source_type": SourceType.OFFICIAL_COMPANY}
        self.claim("Retailer", "https://own.example/about", run=self.run_row(), **page)
        self.claim("Wholesaler", "https://own.example/trade", run=self.run_row(), **page)
        self.assertEqual(self.state(), (None, 1))

    def test_another_companys_claims_are_left_alone(self) -> None:
        other = Company.create("Other", self.user.pk)
        source = Source.objects.create(source_type=SourceType.NEWS_PRESS, url="https://a.example", title="t", provider=ProviderCode.LLM_WEB_SEARCH)
        kept = EvidenceIntake.add_claim(company=other, definition=self.field, value="Retailer", source_type=SourceType.NEWS_PRESS, source=source)
        self.claim("Wholesaler", "https://b.example/2", run=self.run_row())
        kept.refresh_from_db()
        self.assertIsNone(kept.superseded_by_id)
