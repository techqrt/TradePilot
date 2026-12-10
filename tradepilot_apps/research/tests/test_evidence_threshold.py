import logging
from unittest import mock

from tradepilot_apps.common.models import ComplianceStatus, SourceType
from tradepilot_apps.dictionary.models import OwnerType
from tradepilot_apps.evidence.models import ConflictStatus, EvidenceClaim
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.tests.factories import NOW, make_claim, make_definition, make_source
from tradepilot_apps.notes_actions.models import ActionSuggestion
from tradepilot_apps.research.models import EvidenceThreshold, GapReason, GapStatus, ResearchGap, ResearchRun, RunStatus
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.tests.helpers import ResearchTestCase


class EvidenceThresholdTests(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.strict = make_definition("company.business_type", min_source_categories=2)
        self.plain = make_definition("product.primary_product_category")

    def run_with(self, threshold: str | None) -> ResearchRun:
        return ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.user,
                                          criteria_evidence_threshold=threshold)

    def earlier_run(self) -> ResearchRun:
        return ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.user,
                                          status=RunStatus.STOPPED_THRESHOLDS_MET, finished_at=NOW)

    def claim(self, run, definition, value="Brand", source_type=SourceType.OFFICIAL_COMPANY, **source):
        return EvidenceIntake.add_claim(company=self.company, definition=definition, value=value, source_type=source_type,
                                        source=make_source(source_type, url=f"https://example.com/{value}/{source_type}", **source),
                                        research_run=run, supporting_evidence="quote")

    def end(self, run, status=RunStatus.STOPPED_THRESHOLDS_MET) -> list[ResearchGap]:
        ResearchRuns.finish(run.pk, status, "done")
        return list(ResearchGap.objects.filter(company=self.company, reason=GapReason.NEEDS_VERIFICATION).order_by("field_definition__field_key"))

    def keys(self, gaps) -> list[str]:
        return [gap.field_definition.field_key for gap in gaps]

    def test_any_source_or_no_criteria_asks_for_nothing(self) -> None:
        for threshold in (None, EvidenceThreshold.ANY_SOURCE):
            run = self.run_with(threshold)
            self.claim(run, self.strict)
            self.claim(run, self.plain)
            self.assertEqual(self.end(run), [])

    def test_prefer_corroborated_checks_only_the_fields_the_dictionary_wants_corroborated(self) -> None:
        run = self.run_with(EvidenceThreshold.PREFER_CORROBORATED)
        self.claim(run, self.strict)
        self.claim(run, self.plain)
        [gap] = self.end(run)
        self.assertEqual((gap.field_definition_id, gap.status, gap.run_id), (self.strict.pk, GapStatus.OPEN, run.pk))
        self.assertEqual(gap.description, "Only one kind of source so far (Official Company); the research criteria ask for a "
                                          "second independent source.")

    def test_two_independent_checks_every_field_the_run_found(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.strict)
        self.claim(run, self.plain)
        self.assertEqual(self.keys(self.end(run)), ["company.business_type", "product.primary_product_category"])

    def test_two_kinds_of_source_need_nothing_more(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        self.claim(run, self.plain, source_type=SourceType.NEWS_PRESS)
        self.assertEqual(self.end(run), [])

    def test_an_earlier_run_counts_as_a_kind_of_source(self) -> None:
        self.claim(self.earlier_run(), self.plain, source_type=SourceType.NEWS_PRESS)
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        self.assertEqual(self.end(run), [])

    def test_only_fields_this_run_found_are_checked(self) -> None:
        self.claim(self.earlier_run(), self.plain)
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.strict)
        self.assertEqual(self.keys(self.end(run)), ["company.business_type"])

    def test_a_restricted_source_does_not_count_as_the_second_kind(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        self.claim(run, self.plain, source_type=SourceType.NEWS_PRESS, compliance_status=ComplianceStatus.RESTRICTED)
        self.assertEqual(self.keys(self.end(run)), ["product.primary_product_category"])

    def test_a_field_found_only_on_a_restricted_source_gets_no_gap_and_no_error(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain, compliance_status=ComplianceStatus.RESTRICTED)
        with self.assertNoLogs("tradepilot_apps.research.services.runs", logging.ERROR):
            self.assertEqual(self.end(run), [])

    def test_a_replaced_claim_no_longer_counts(self) -> None:
        older = make_claim(self.company, self.plain, "Brand", source_type=SourceType.NEWS_PRESS)
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        EvidenceIntake.add_claim(company=self.company, definition=self.plain, value="Brand", source_type=SourceType.OFFICIAL_COMPANY,
                                 source=make_source(), research_run=run, supporting_evidence="quote", supersedes=older)
        self.assertEqual(self.keys(self.end(run)), ["product.primary_product_category"])

    def test_a_deactivated_company_gets_no_gap(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        type(self.company).objects.filter(pk=self.company.pk).update(is_active=False)
        self.assertEqual(self.end(run), [])

    def test_a_persons_entry_does_not_count_as_the_second_kind(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        EvidenceIntake.add_claim(company=self.company, definition=self.plain, value="Brand", source_type=SourceType.USER_ENTRY,
                                 entered_by=self.user)
        self.assertEqual(self.keys(self.end(run)), ["product.primary_product_category"])

    def test_a_field_in_an_open_conflict_is_left_to_the_conflict(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain, value="Brand")
        self.claim(run, self.plain, value="Retailer")
        self.assertTrue(EvidenceClaim.objects.filter(field_definition=self.plain, conflict_set__status=ConflictStatus.OPEN).exists())
        self.assertEqual(self.end(run), [])

    def test_sales_fields_are_not_checked(self) -> None:
        sales = make_definition("internal.next_step", owner_type=OwnerType.SALES)
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        make_claim(self.company, sales, "Call", research_run=run)  # older research claims may sit on a field now sales-owned
        self.assertEqual(self.end(run), [])

    def test_a_gap_marked_will_not_resolve_is_not_raised_again(self) -> None:
        ResearchGap.objects.create(company=self.company, field_definition=self.plain, reason=GapReason.NEEDS_VERIFICATION,
                                   status=GapStatus.WONT_RESOLVE, description="x")
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        self.end(run)
        self.assertFalse(ResearchGap.objects.filter(company=self.company, status=GapStatus.OPEN).exists())

    def test_a_cancelled_run_asks_for_nothing(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        self.assertEqual(self.end(run, RunStatus.CANCELLED), [])

    def test_the_gap_becomes_a_research_suggestion(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        self.end(run)
        self.assertTrue(ActionSuggestion.objects.filter(company=self.company, title__contains="product.primary_product_category").exists())

    def test_a_failure_never_changes_how_the_run_ended(self) -> None:
        run = self.run_with(EvidenceThreshold.TWO_INDEPENDENT)
        self.claim(run, self.plain)
        with mock.patch("tradepilot_apps.research.agents.common.open_gap", side_effect=RuntimeError("boom")), \
                self.assertLogs("tradepilot_apps.research.services.runs", logging.ERROR):
            self.assertEqual(self.end(run), [])
        run.refresh_from_db()
        self.assertEqual(run.status, RunStatus.STOPPED_THRESHOLDS_MET)
