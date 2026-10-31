from tradepilot_apps.common.models import ComplianceStatus, SourceType
from tradepilot_apps.evidence.models import ConflictSet
from tradepilot_apps.evidence.tests.factories import make_source
from tradepilot_apps.notes_actions.models import Note
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.notes_actions.tests.test_suggestion_intake import IntakeTestCase
from tradepilot_apps.research.models import ResearchGap


class RestrictedAfterLinkingTests(IntakeTestCase):
    """Evidence can become RESTRICTED after a note, a suggestion, a conflict decision or a gap already points at it
    (the provider terms change, or compliance reviews a source). From then on no read may show that claim's id, count it,
    or count its source category, for any user: the claim list hides it by default, so every other read must agree."""

    def setUp(self) -> None:
        super().setUp()
        self.confirm_identity()

    def restrict(self, source) -> None:
        source.compliance_status = ComplianceStatus.RESTRICTED
        source.save()

    def two_claims(self):
        """One claim from a source that stays public and one from a source that is restricted later."""
        public_source, later_restricted = make_source(SourceType.OFFICIAL_COMPANY), make_source(SourceType.NEWS_PRESS)
        public = self.research(self.status_field, "Active", source=public_source, source_type=SourceType.OFFICIAL_COMPANY)
        hidden = self.research(self.status_field, "Active", source=later_restricted, source_type=SourceType.NEWS_PRESS)
        return public, hidden, later_restricted

    def test_a_note_stops_showing_a_claim_whose_source_became_restricted(self) -> None:
        public, hidden, source = self.two_claims()
        note = Note.create(self.company.pk, "Checked both", self.user.pk, evidence_claim_ids=[public.pk, hidden.pk])
        self.restrict(source)
        detail = self.get("notes-note-get", note_id=note.pk).json()["data"]
        listed = self.get("notes-note-get-all", company_id=self.company.pk).json()["data"]["data"][0]
        self.assertEqual(detail["evidenceClaimIds"], [public.pk])
        self.assertEqual((detail["evidenceClaimCount"], listed["evidenceClaimCount"]), (1, 1))

    def test_a_suggestion_stops_showing_or_counting_a_claim_whose_source_became_restricted(self) -> None:
        public, hidden, source = self.two_claims()
        suggestion = SuggestionIntake.store(self.draft(evidence_claim_ids=(public.pk, hidden.pk))).suggestion
        before = self.get("notes-suggestion-get", suggestion_id=suggestion.pk).json()["data"]
        self.assertEqual((before["evidenceClaimCount"], before["evidenceSourceCategoryCount"]), (2, 2))
        self.restrict(source)
        detail = self.get("notes-suggestion-get", suggestion_id=suggestion.pk).json()["data"]
        listed = self.get("notes-suggestion-get-all", company_id=self.company.pk).json()["data"]["data"][0]
        self.assertEqual(detail["evidenceClaimIds"], [public.pk])
        for row in (detail, listed):
            self.assertEqual((row["evidenceClaimCount"], row["evidenceSourceCategoryCount"]), (1, 1))

    def test_a_conflict_does_not_count_or_name_a_restricted_claim(self) -> None:
        first, second = self.conflict()
        conflict = ConflictSet.objects.get(company=self.company)
        ConflictSet.resolve(conflict.pk, second.pk, self.manager, "Registry is right")
        before = self.get("evidence-conflict-get-all", company_id=self.company.pk).json()["data"]["data"][0]
        self.assertEqual((before["claimCount"], before["selectedClaimId"]), (2, second.pk))
        self.restrict(second.source)
        row = self.get("evidence-conflict-get-all", company_id=self.company.pk).json()["data"]["data"][0]
        self.assertEqual((row["claimCount"], row["selectedClaimId"]), (1, None))

    def test_a_gap_does_not_name_the_restricted_claim_that_closed_it(self) -> None:
        claim = self.research(self.status_field, "Active")
        gap = ResearchGap.objects.create(company=self.company, field_definition=self.status_field, description="Is it active?",
                                         reason="UNKNOWN", status="RESOLVED", resolved_by_claim=claim)
        self.assertEqual(self.get("research-gap-get-all").json()["data"]["data"][0]["resolvedByClaimId"], claim.pk)
        self.restrict(claim.source)
        self.assertEqual(self.get("research-gap-get-all").json()["data"]["data"][0]["resolvedByClaimId"], None)
        self.assertEqual(gap.resolved_by_claim_id, claim.pk)  # the link itself is untouched; it is only not shown
