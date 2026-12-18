import logging
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError

from tradepilot_apps.common.models import SourceType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.research.models import GapReason, GapStatus, ResearchGap
from tradepilot_apps.research.services.suggestion_source import MAX_GAPS, SOURCE_NAME, ResearchSuggestionSource
from tradepilot_apps.scoring.models import OpportunityKind, ProductOpportunity


class SourceTestCase(EvidenceApiTestCase):
    def gap(self, label: str = "Marketplaces", reason: str = GapReason.NEEDS_VERIFICATION, definition=None, company=None, **fields) -> ResearchGap:
        definition = definition if definition is not None else make_definition(f"gap.{label.lower().replace(' ', '_')}", label=label)
        return ResearchGap.objects.create(company=company or self.company, field_definition=definition, description=f"{label} not confirmed",
                                          reason=reason, **fields)

    def opportunity(self, title: str, rank: int, claims=(), run=None, company=None) -> ProductOpportunity:
        row = ProductOpportunity.objects.create(company=company or self.company, opportunity_kind=OpportunityKind.TOP_OPPORTUNITY, rank=rank,
                                                title=title, rationale=f"Matches {title}", generated_by="research:tanshu_fit", research_run=run)
        row.evidence_claims.set(claims)
        return row

    def drafts(self, company=None):
        return ResearchSuggestionSource().suggest((company or self.company).pk)

    def confirm(self, company=None) -> None:
        Company.record_identity((company or self.company).pk, 100, resolved=True)


class GapRuleTests(SourceTestCase):
    def test_an_open_gap_becomes_a_research_gap_suggestion_that_says_what_is_missing(self) -> None:
        self.gap("Marketplaces", recommended_research="Check the retailer pages")
        [draft] = self.drafts()
        self.assertEqual((draft.suggestion_type, draft.title, draft.generated_by), ("RESEARCH_GAP", "Research: Marketplaces", SOURCE_NAME))
        self.assertIn("Marketplaces not confirmed", draft.missing_information)
        self.assertIn("Check the retailer pages", draft.missing_information)
        self.assertEqual(draft.dedupe_key, f"rules:gap:{ResearchGap.objects.get().field_definition_id}:NEEDS_VERIFICATION")

    def test_a_company_wide_gap_names_the_company(self) -> None:
        ResearchGap.objects.create(company=self.company, description="Identity is unclear", reason=GapReason.AMBIGUOUS)
        [draft] = self.drafts()
        self.assertEqual((draft.title, draft.dedupe_key), ("Research: the company's identity", "rules:gap:0:AMBIGUOUS"))

    def test_resolved_restricted_and_conflicting_gaps_are_left_out(self) -> None:
        self.gap("A", status=GapStatus.RESOLVED)
        self.gap("B", GapReason.RESTRICTED)
        self.gap("C", GapReason.CONFLICTING)
        self.gap("D", GapReason.UNKNOWN, status=GapStatus.WONT_RESOLVE)
        self.assertEqual(self.drafts(), [])

    def test_gaps_of_other_companies_are_not_used(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        self.gap("Marketplaces", company=other)
        self.assertEqual(self.drafts(), [])

    def test_at_most_five_and_the_most_useful_first(self) -> None:
        order = [GapReason.UNKNOWN, GapReason.UNAVAILABLE, GapReason.AMBIGUOUS, GapReason.BELOW_THRESHOLD, GapReason.NEEDS_VERIFICATION]
        for number, reason in enumerate(order * 2):
            self.gap(f"Field {number}", reason)
        drafts = self.drafts()
        self.assertEqual(len(drafts), MAX_GAPS)
        self.assertEqual([draft.dedupe_key.rsplit(":", 1)[1] for draft in drafts], ["NEEDS_VERIFICATION", "NEEDS_VERIFICATION", "BELOW_THRESHOLD", "BELOW_THRESHOLD", "AMBIGUOUS"])
        self.assertEqual(drafts[0].priority_hint, "MEDIUM")
        self.assertEqual(drafts[-1].priority_hint, "LOW")


class ConflictRuleTests(SourceTestCase):
    def test_an_open_conflict_asks_for_a_decision_and_cites_its_claims(self) -> None:
        claims = self.conflict()
        [draft] = self.drafts()
        self.assertEqual((draft.suggestion_type, draft.title, draft.priority_hint), ("RESEARCH_GAP", "Decide the conflict on Status", "HIGH"))
        self.assertEqual(sorted(draft.evidence_claim_ids), sorted(claim.pk for claim in claims))
        self.assertIn("manager or admin", draft.missing_information)

    def test_a_decided_conflict_makes_no_suggestion(self) -> None:
        from tradepilot_apps.evidence.models import ConflictSet

        claims = self.conflict()
        ConflictSet.accept_as_unresolved(ConflictSet.objects.get().pk, self.manager, "Both are right")
        self.assertEqual([d for d in self.drafts() if d.dedupe_key.startswith("rules:conflict")], [])
        self.assertTrue(claims)

    def test_a_restricted_claim_is_never_cited(self) -> None:
        self.research(self.status_field, "Retailer", source_type=SourceType.OFFICIAL_COMPANY)
        self.research(self.status_field, "Wholesaler", source=self.restricted_source())
        [draft] = self.drafts()
        self.assertEqual(len(draft.evidence_claim_ids), 1)


class OpportunityRuleTests(SourceTestCase):
    def test_a_top_opportunity_becomes_a_pitch_suggestion_citing_its_evidence(self) -> None:
        claim = self.research(self.status_field, "Throws")
        row = self.opportunity("Insulated jacket", 1, [claim])
        [draft] = self.drafts()
        self.assertEqual((draft.suggestion_type, draft.title, draft.evidence_claim_ids), ("NEXT_ACTION", "Prepare a pitch: Insulated jacket", (claim.pk,)))
        self.assertEqual(draft.dedupe_key, "rules:opportunity:insulated jacket")
        self.assertEqual(draft.rationale, "Matches Insulated jacket")

    def test_the_same_product_in_a_later_run_has_the_same_key(self) -> None:
        from tradepilot_apps.research.models import ResearchRun

        first = ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.admin)
        ResearchRun.objects.filter(pk=first.pk).update(status="CANCELLED", finished_at=first.created_at)
        second = ResearchRun.objects.create(company=self.company, objective="y", max_source_queries=5, requested_by=self.admin)
        self.opportunity("Pet  Beds", 1, run=first)
        [before] = self.drafts()
        self.opportunity("pet beds", 1, run=second)
        [after] = self.drafts()
        self.assertEqual(before.dedupe_key, after.dedupe_key)

    def test_only_the_newest_runs_rows_are_used_best_rank_first_and_never_white_space(self) -> None:
        from tradepilot_apps.research.models import ResearchRun

        old = ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.admin)
        ResearchRun.objects.filter(pk=old.pk).update(status="CANCELLED", finished_at=old.created_at)
        new = ResearchRun.objects.create(company=self.company, objective="y", max_source_queries=5, requested_by=self.admin)
        self.opportunity("Old pick", 1, run=old)
        self.opportunity("Second", 2, run=new)
        self.opportunity("First", 1, run=new)
        ProductOpportunity.objects.create(company=self.company, opportunity_kind=OpportunityKind.WHITE_SPACE, title="Space", rationale="r", generated_by="x", research_run=new)
        self.assertEqual([d.title for d in self.drafts()], ["Prepare a pitch: First", "Prepare a pitch: Second"])

    def test_a_restricted_claim_is_not_cited(self) -> None:
        open_claim = self.research(self.status_field, "Throws")
        hidden = self.research(self.status_field, "Rugs", source=self.restricted_source())
        self.opportunity("Jacket", 1, [open_claim, hidden])
        [pitch] = [draft for draft in self.drafts() if draft.dedupe_key.startswith("rules:opportunity")]
        self.assertEqual(pitch.evidence_claim_ids, (open_claim.pk,))

    def test_claims_of_another_company_are_not_cited(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        foreign = self.research(self.status_field, "Throws", company=other)
        self.opportunity("Jacket", 1, [foreign])
        self.assertEqual(self.drafts()[0].evidence_claim_ids, ())


class SourceThroughIntakeTests(SourceTestCase):
    def test_nothing_is_stored_by_the_source_itself(self) -> None:
        self.gap()
        self.drafts()
        self.assertFalse(ActionSuggestion.objects.exists())

    def test_a_company_that_is_gone_gives_nothing(self) -> None:
        self.gap()
        Company.remove(self.company.pk)
        self.assertEqual(self.drafts(), [])

    def test_everything_stored_is_inferred_and_no_action_is_created(self) -> None:
        self.gap()
        self.conflict()
        stored = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual(len(stored), 2)
        self.assertEqual({item.suggestion.verification_status for item in stored}, {"INFERRED"})
        self.assertEqual({item.suggestion.state for item in stored}, {"SUGGESTED"})
        self.assertEqual({item.suggestion.generated_by for item in stored}, {SOURCE_NAME})
        self.assertFalse(Action.objects.exists())

    def test_a_pitch_waits_as_a_research_gap_until_identity_is_confirmed(self) -> None:
        claim = self.research(self.status_field, "Throws")
        self.opportunity("Jacket", 1, [claim])
        [item] = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual((item.held_back, item.suggestion.suggestion_type), (True, "RESEARCH_GAP"))
        self.assertEqual(item.suggestion.title, "Resolve identity first: Prepare a pitch: Jacket")
        self.assertEqual(item.suggestion.body, "")

    def test_with_identity_confirmed_the_pitch_is_a_recommendation_with_evidence(self) -> None:
        self.confirm()
        claim = self.research(self.status_field, "Throws")
        self.opportunity("Jacket", 1, [claim])
        [item] = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual((item.held_back, item.suggestion.suggestion_type, item.suggestion.priority_hint), (False, "NEXT_ACTION", "MEDIUM"))
        self.assertEqual(list(item.suggestion.evidence_claims.values_list("pk", flat=True)), [claim.pk])

    def test_a_pitch_without_evidence_is_held_back_even_with_identity_confirmed(self) -> None:
        self.confirm()
        self.opportunity("Jacket", 1)
        [item] = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual((item.held_back, item.suggestion.title), (True, "Needs evidence: Prepare a pitch: Jacket"))

    def test_running_twice_stores_nothing_new_and_a_dismissed_one_stays_dismissed(self) -> None:
        self.gap()
        first = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        ActionSuggestion.dismiss(first[0].suggestion.pk, self.user, "Not now")
        second = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual([item.created for item in second], [False])
        self.assertEqual(ActionSuggestion.objects.count(), 1)
        self.assertEqual(ActionSuggestion.objects.get().state, "DISMISSED")

    def test_a_gap_for_a_new_reason_gets_its_own_suggestion(self) -> None:
        definition = make_definition("gap.shared", label="Shared")
        self.gap(definition=definition, reason=GapReason.UNKNOWN)
        SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.gap(definition=definition, reason=GapReason.NEEDS_VERIFICATION)
        stored = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual(sorted(item.created for item in stored), [False, True])

    def test_the_log_holds_counts_and_ids_only(self) -> None:
        self.gap("Zzyzx Privatelabel")
        with self.assertLogs(level=logging.DEBUG) as logs:
            SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertNotIn("Zzyzx", "\n".join(logs.output))


class CommandTests(SourceTestCase):
    def run_command(self, company_id: int) -> str:
        out = StringIO()
        call_command("suggest_for_company", company_id, stdout=out)
        return out.getvalue()

    def test_it_reports_what_it_stored(self) -> None:
        self.gap()
        text = self.run_command(self.company.pk)
        self.assertIn("1 proposed: 1 new, 0 already stored, 0 held back", text)
        self.assertIn("[RESEARCH_GAP] Research: Marketplaces", text)
        self.assertEqual(ActionSuggestion.objects.count(), 1)

    def test_a_second_run_says_it_is_already_stored(self) -> None:
        self.gap()
        self.run_command(self.company.pk)
        self.assertIn("1 proposed: 0 new, 1 already stored", self.run_command(self.company.pk))

    def test_an_unknown_company_is_an_error(self) -> None:
        with self.assertRaises(CommandError):
            self.run_command(99999)
