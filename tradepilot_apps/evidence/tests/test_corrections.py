"""People correcting what is known: adding evidence, closing a research gap, reopening a decided conflict."""
from django.db import IntegrityError, transaction

from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import ConflictDecision, ConflictSet, ConflictStatus, ErasedPerson, EvidenceClaim, ProfileField
from tradepilot_apps.evidence.models.erased_person import email_hash, name_hash
from tradepilot_apps.evidence.services.erasure import Target, erase
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import ActionSuggestion
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.notes_actions.services.suggestion_source import SuggestionDraft
from tradepilot_apps.research.agents.common import close_gaps, open_gap
from tradepilot_apps.research.models import GapReason, GapStatus, ResearchGap
from tradepilot_apps.research.services.suggestion_source import gap_key


class CorrectionTestCase(EvidenceApiTestCase):
    """`self.user` (SALES) is the sales owner of the company, so may edit it; `other.sales` may not."""

    def setUp(self) -> None:
        super().setUp()
        Company.update(self.company.pk, {"owner_id": self.user.pk})
        self.company.refresh_from_db()

    def profile(self, definition):
        return ProfileField.objects.get(company=self.company, field_definition=definition)


class AddEvidenceTests(CorrectionTestCase):
    def add(self, value, field_key: str = "company.status", **extra):
        return self.post("evidence-claim-create", {"company_id": self.company.pk, "field_key": field_key, "value": value, **extra})

    def test_a_persons_entry_is_user_provided_under_their_name_with_the_note(self) -> None:
        response = self.add("Active", note="  Told by their office  ", verification_status="VERIFIED", confidence=100, source_type="NEWS_PRESS")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual((data["verificationStatus"], data["sourceType"], data["enteredById"], data["confidence"], data["supportingEvidence"]),
                         ("USER_PROVIDED", "USER_ENTRY", self.user.pk, None, "Told by their office"))
        self.assertFalse(data["isAiGenerated"])
        self.assertEqual(self.profile(self.status_field).verification_status, "USER_PROVIDED")

    def test_a_value_that_disagrees_with_research_opens_a_conflict_and_edits_nothing(self) -> None:
        researched = self.research(self.status_field, "Active")
        data = self.add("Dissolved").json()["data"]
        self.assertIsNotNone(data["conflictSetId"])
        researched.refresh_from_db()
        self.assertEqual((researched.value, researched.superseded_by_id), ("Active", None))
        field = self.profile(self.status_field)
        self.assertEqual((field.verification_status, field.value), ("CONFLICTING", None))

    def test_their_own_correction_supersedes_their_earlier_entry(self) -> None:
        first = self.add("Active").json()["data"]["claimId"]
        second = self.add("Dormant").json()["data"]
        self.assertIsNone(second["conflictSetId"])
        self.assertEqual(EvidenceClaim.objects.get(pk=first).superseded_by_id, second["claimId"])

    def test_a_list_value_is_added_to_the_list(self) -> None:
        self.research(self.tags, ["Amazon"])
        self.assertEqual(self.add(["Etsy"], "channels.marketplaces").status_code, 201)
        self.assertEqual(sorted(self.profile(self.tags).value), ["Amazon", "Etsy"])

    def test_it_does_not_close_the_gaps_of_the_field(self) -> None:
        gap = ResearchGap.objects.create(company=self.company, field_definition=self.status_field, reason=GapReason.UNKNOWN, description="x")
        self.add("Active")
        gap.refresh_from_db()
        self.assertEqual(gap.status, GapStatus.OPEN)

    def test_who_may_add(self) -> None:
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.add("Active").status_code, 403)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.add("Active").status_code, 201)
        self.assertEqual(EvidenceClaim.objects.count(), 1)

    def test_what_cannot_be_written(self) -> None:
        make_definition("internal.sales_owner", owner_type=OwnerType.SALES, module="INTERNAL_RELATIONSHIP")
        make_definition("company.locked", allow_user_entry=False)
        make_definition("internal.derived_thing", owner_type=OwnerType.DERIVED, allow_user_entry=False, module="INTERNAL_RELATIONSHIP")
        for field_key, expected, words in (
            ("internal.opportunity_stage", 409, "profile/field/update"), ("internal.sales_owner", 409, "owner_id"),
            ("company.locked", 403, "does not accept user entry"), ("internal.derived_thing", 409, "computed"), ("no.such", 404, "Field not found"),
        ):
            with self.subTest(field=field_key):
                response = self.add("x", field_key)
                self.assertEqual(response.status_code, expected, response.content)
                self.assertIn(words, str(response.json()))
        self.assertEqual(EvidenceClaim.objects.count(), 0)

    def test_bad_input_and_a_missing_company(self) -> None:
        for payload in ({"value": None}, {"value": 5}, {"value": "  "}, {"value": "x", "note": "y" * 5001}):
            with self.subTest(payload=payload):
                response = self.post("evidence-claim-create", {"company_id": self.company.pk, "field_key": "company.status", **payload})
                self.assertEqual(response.status_code, 400, response.content)
        Company.remove(self.company.pk)
        self.assertEqual(self.add("Active").status_code, 404)

    def test_an_erased_person_is_not_written_again(self) -> None:
        ErasedPerson.objects.create(name_hash=name_hash("Priya Privatename"), email_hash=email_hash("priya@example.com"), erased_by=self.admin)
        for value, note in (("Priya Privatename, Buyer", ""), ("Buyer: PRIYA@example.com", ""), ("Active", "ask priya@example.com today")):
            with self.subTest(value=value, note=note):
                self.assertEqual(self.add(value, note=note).status_code, 409)
        self.assertEqual(EvidenceClaim.objects.count(), 0)


class GapDecisionTests(CorrectionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.gap = ResearchGap.objects.create(company=self.company, field_definition=self.status_field, reason=GapReason.UNKNOWN, description="x")

    def close(self, status: str, note: str = "Checked by phone", gap: ResearchGap | None = None):
        return self.put("research-gap-close", {"gap_id": (gap or self.gap).pk, "status": status, "note": note})

    def test_closing_keeps_the_gap_and_says_who_when_and_why(self) -> None:
        response = self.close("WONT_RESOLVE", "  Not public  ")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["status"], data["decidedById"], data["decidedByName"], data["decisionNote"]),
                         ("WONT_RESOLVE", self.user.pk, self.user.name, "Not public"))
        self.assertIsNotNone(data["decidedAt"])
        row = self.get("research-gap-get-all", company_id=self.company.pk).json()["data"]["data"][0]
        self.assertEqual((row["gapId"], row["decisionNote"]), (self.gap.pk, "Not public"))

    def test_it_can_be_opened_again_and_the_claim_link_goes(self) -> None:
        claim = self.research(self.status_field, "Active")
        close_gaps(self.company, self.status_field, claim)
        data = self.close("OPEN", "That page was wrong").json()["data"]
        self.assertEqual((data["status"], data["resolvedByClaimId"], data["decisionNote"]), ("OPEN", None, "That page was wrong"))

    def test_a_resolution_by_research_shows_no_persons_decision(self) -> None:
        self.close("RESOLVED")
        self.close("OPEN")
        close_gaps(self.company, self.status_field, self.research(self.status_field, "Active"))
        self.gap.refresh_from_db()
        self.assertEqual((self.gap.status, self.gap.decided_by_id, self.gap.decided_at, self.gap.decision_note), ("RESOLVED", None, None, ""))

    def test_research_does_not_raise_a_set_aside_gap_again_even_for_a_new_version(self) -> None:
        self.close("WONT_RESOLVE")
        open_gap(self.company, self.status_field, GapReason.UNKNOWN, "again", None)
        FieldDefinition.objects.filter(pk=self.status_field.pk).update(dictionary_status="DEPRECATED")
        newer = make_definition("company.status", version=2)
        open_gap(self.company, newer, GapReason.UNKNOWN, "again", None)
        self.assertEqual(ResearchGap.objects.count(), 1)
        open_gap(self.company, self.status_field, GapReason.AMBIGUOUS, "another reason", None)
        open_gap(self.company, self.model_field, GapReason.UNKNOWN, "another field", None)
        open_gap(self.company, None, GapReason.UNKNOWN, "company level", None)
        self.assertEqual(ResearchGap.objects.count(), 4)

    def test_a_resolved_gap_may_be_raised_again(self) -> None:
        self.close("RESOLVED")
        open_gap(self.company, self.status_field, GapReason.UNKNOWN, "again", None)
        self.assertEqual(ResearchGap.objects.filter(status=GapStatus.OPEN).count(), 1)

    def test_the_same_status_or_a_second_open_one_is_a_409(self) -> None:
        self.assertEqual(self.close("OPEN").status_code, 409)
        self.close("RESOLVED")
        again = self.close("RESOLVED", "Twice")
        self.assertEqual(again.status_code, 409)
        self.assertIn("already has this status", str(again.json()))
        ResearchGap.objects.create(company=self.company, field_definition=self.status_field, reason=GapReason.UNKNOWN, description="new")
        response = self.close("OPEN")
        self.assertEqual(response.status_code, 409)
        self.assertIn("already exists", str(response.json()))

    def test_who_may_decide_and_what_is_required(self) -> None:
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.close("RESOLVED").status_code, 403)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.close("RESOLVED", "   ").status_code, 400)
        self.assertEqual(self.close("DONE").status_code, 400)
        self.assertEqual(self.put("research-gap-close", {"gap_id": 999999, "status": "RESOLVED", "note": "x"}).status_code, 404)
        self.assertEqual(self.close("RESOLVED").status_code, 200)
        Company.remove(self.company.pk)
        self.assertEqual(self.close("OPEN").status_code, 404)
        self.assertIsNone(ResearchGap.get(self.gap.pk, ["gap_id"]))

    def test_the_waiting_suggestion_about_the_gap_is_dismissed_on_closing(self) -> None:
        key = gap_key(self.status_field.pk, GapReason.UNKNOWN)
        suggestion = SuggestionIntake.store(SuggestionDraft(
            company_id=self.company.pk, suggestion_type="RESEARCH_GAP", title="Research: Status", dedupe_key=key,
            generated_by="test", rationale="A gap is open", missing_information="Status")).suggestion
        self.close("RESOLVED")
        suggestion.refresh_from_db()
        self.assertEqual((suggestion.state, suggestion.decided_by_id), ("DISMISSED", self.user.pk))
        self.assertEqual(ActionSuggestion.objects.count(), 1)

    def test_a_half_filled_decision_cannot_be_stored(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            ResearchGap.objects.filter(pk=self.gap.pk).update(decision_note="no author")


class ReopenConflictTests(CorrectionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.first, self.second = self.conflict()
        self.conflict_id = ConflictSet.objects.get().pk
        self.sign_in_as("manager@example.com")

    def resolve(self, claim_id: int | None = None, note: str = "Registry wins"):
        payload = {"conflict_id": self.conflict_id, "note": note}
        payload.update({"claim_id": claim_id} if claim_id else {"accept_as_unresolved": True})
        response = self.put("evidence-conflict-resolve", payload)
        self.assertEqual(response.status_code, 200, response.content)

    def reopen(self, note: str = "New facts", conflict_id: int | None = None):
        return self.put("evidence-conflict-reopen", {"conflict_id": conflict_id or self.conflict_id, "note": note})

    def test_reopening_keeps_the_earlier_decision_and_the_claims(self) -> None:
        self.resolve(self.first.pk)
        response = self.reopen("  Registry was out of date  ")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["status"], data["selectedClaimId"], data["resolvedById"], data["resolutionNote"], data["claimCount"]),
                         ("OPEN", None, None, "", 2))
        [earlier] = data["earlierDecisions"]
        self.assertEqual((earlier["outcome"], earlier["selectedClaimId"], earlier["resolutionNote"], earlier["resolvedById"],
                          earlier["reopenedById"], earlier["reopenNote"]),
                         ("RESOLVED", self.first.pk, "Registry wins", self.manager.pk, self.manager.pk, "Registry was out of date"))
        self.assertEqual(self.profile(self.status_field).verification_status, "CONFLICTING")
        listed = self.get("evidence-conflict-get-all").json()["data"]["data"][0]
        self.assertEqual(len(listed["earlierDecisions"]), 1)
        self.assertNotIn("earlierDecisions", self.get("evidence-conflict-get-all", values="conflictId").json()["data"]["data"][0])

    def test_it_can_be_decided_again_and_each_earlier_decision_stays(self) -> None:
        self.resolve(self.first.pk)
        self.reopen()
        self.resolve(self.second.pk, "Second look")
        self.assertEqual(self.profile(self.status_field).value, "Wholesaler")
        data = self.reopen("Third look").json()["data"]
        self.assertEqual([row["selectedClaimId"] for row in data["earlierDecisions"]], [self.first.pk, self.second.pk])

    def test_an_accepted_disagreement_can_be_reopened(self) -> None:
        self.resolve()
        data = self.reopen().json()["data"]
        self.assertEqual((data["status"], data["earlierDecisions"][0]["outcome"]), ("OPEN", "ACCEPTED_AS_UNRESOLVED"))

    def test_a_claim_added_in_agreement_after_the_decision_joins_the_reopened_conflict(self) -> None:
        self.resolve(self.first.pk)
        agreeing = self.research(self.status_field, "Retailer", source_type=SourceType.NEWS_PRESS)
        self.assertIsNone(agreeing.conflict_set_id)
        self.assertEqual(self.reopen().json()["data"]["claimCount"], 3)

    def test_only_a_manager_or_admin_with_a_reason(self) -> None:
        self.resolve(self.first.pk)
        self.assertEqual(self.reopen("   ").status_code, 400)
        self.sign_in()
        self.assertEqual(self.reopen().status_code, 403)
        with self.assertRaisesMessage(Exception, "manager or an admin"):
            ConflictSet.reopen(self.conflict_id, self.user, "x")
        self.assertEqual(ConflictDecision.objects.count(), 0)

    def test_refusals(self) -> None:
        self.assertIn("still open", str(self.reopen().json()))
        self.assertEqual(self.reopen(conflict_id=999999).status_code, 404)
        self.resolve(self.first.pk)
        self.research(self.status_field, "Distributor", source_type=SourceType.NEWS_PRESS)  # a newer conflict
        response = self.reopen()
        self.assertEqual(response.status_code, 409)
        self.assertIn("latest", str(response.json()))

    def test_nothing_changes_when_the_values_no_longer_disagree(self) -> None:
        self.resolve(self.first.pk)
        # the losing claim is replaced by its own source, which now agrees with the winner
        self.research(self.status_field, "Retailer", source=self.second.source)
        response = self.reopen()
        self.assertEqual(response.status_code, 409, response.content)
        self.assertIn("no longer disagrees", str(response.json()))
        conflict = ConflictSet.objects.get(pk=self.conflict_id)
        self.assertEqual((conflict.status, conflict.selected_claim_id, ConflictDecision.objects.count()),
                         (ConflictStatus.RESOLVED, self.first.pk, 0))
        self.assertEqual(self.profile(self.status_field).value, "Retailer")

    def test_a_restricted_claim_is_not_named_in_the_history(self) -> None:
        self.resolve(self.first.pk)
        self.reopen()
        self.first.source.compliance_status = "RESTRICTED"
        self.first.source.save()
        listed = self.get("evidence-conflict-get-all").json()["data"]["data"][0]
        self.assertIsNone(listed["earlierDecisions"][0]["selectedClaimId"])


class ErasureAfterReopeningTests(CorrectionTestCase):
    def conflict_with_history(self, values) -> None:
        claims = self.conflict(values=values)
        conflict = ConflictSet.objects.get()
        ConflictSet.resolve(conflict.pk, claims[0].pk, self.manager, "Priya Privatename said so")
        ConflictSet.reopen(conflict.pk, self.manager, "Priya Privatename changed their mind")

    def test_history_is_scrubbed_and_stops_naming_a_removed_claim(self) -> None:
        self.conflict_with_history(("Priya Privatename", "Wholesaler"))
        erase(Target("Priya Privatename"), self.admin)
        earlier = ConflictDecision.objects.get()
        self.assertIsNone(earlier.selected_claim_id)
        self.assertNotIn("Priya", earlier.resolution_note + earlier.reopen_note)

    def test_a_conflict_left_with_no_claims_goes_with_its_history(self) -> None:
        self.conflict_with_history(("Priya Privatename", "Priya Privatename, Owner"))
        erase(Target("Priya Privatename"), self.admin)
        self.assertEqual((ConflictSet.objects.count(), ConflictDecision.objects.count()), (0, 0))
