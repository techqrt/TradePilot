"""A manager confirms a researched claim against the source it already cites."""
from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import ErasedPerson, EvidenceClaim, ProfileField
from tradepilot_apps.evidence.models.erased_person import email_hash, name_hash
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition

QUOTE = "Status: Active, as printed on the registry page"


class VerifyClaimTestCase(EvidenceApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.sign_in_as("manager@example.com")

    def researched(self, value="Active", definition=None, **extra) -> EvidenceClaim:
        return self.research(definition or self.status_field, value, supporting_evidence=QUOTE, **extra)

    def verify(self, claim, note="Checked the registry page myself"):
        return self.post("evidence-claim-verify", {"claim_id": claim.pk, "note": note})

    def profile(self, definition) -> ProfileField:
        return ProfileField.objects.get(company=self.company, field_definition=definition)


class ConfirmTests(VerifyClaimTestCase):
    def test_a_confirmation_is_a_new_verified_claim_that_keeps_the_source_and_the_quote(self) -> None:
        original = self.researched(source_type=SourceType.GOVERNMENT_REGISTRY)
        response = self.verify(original)
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual((data["value"], data["verificationStatus"], data["sourceType"], data["sourceId"], data["enteredById"]),
                         ("Active", "VERIFIED", "GOVERNMENT_REGISTRY", original.source_id, self.manager.pk))
        self.assertIsNotNone(data["lastVerifiedAt"])
        self.assertFalse(data["isAiGenerated"])
        self.assertTrue(data["supportingEvidence"].startswith(QUOTE))
        self.assertIn("Checked the registry page myself", data["supportingEvidence"])

    def test_the_old_claim_is_kept_and_replaced(self) -> None:
        original = self.researched()
        new_id = self.verify(original).json()["data"]["claimId"]
        original.refresh_from_db()
        self.assertEqual((original.superseded_by_id, original.verification_status, original.value),
                         (new_id, VerificationStatus.UNVERIFIED, "Active"))
        self.assertEqual(EvidenceClaim.objects.filter(company=self.company, superseded_by__isnull=True).count(), 1)

    def test_the_profile_becomes_verified_when_one_category_is_enough_and_there_is_no_conflict(self) -> None:
        self.verify(self.researched())
        field = self.profile(self.status_field)
        self.assertEqual((field.verification_status, field.value), ("VERIFIED", "Active"))
        self.assertIsNone(self.conflict_of(self.status_field))

    def conflict_of(self, definition):
        return self.profile(definition).conflict_set_id

    def test_a_confirmation_never_adds_a_source_category(self) -> None:
        two = make_definition("company.employees_text", label="Employees", min_source_categories=2)
        first = self.research(two, "50", supporting_evidence=QUOTE, source_type=SourceType.OFFICIAL_COMPANY)
        second = self.research(two, "50", supporting_evidence=QUOTE, source_type=SourceType.GOVERNMENT_REGISTRY)
        self.assertEqual(self.verify(first).status_code, 201)
        self.assertNotEqual(self.profile(two).verification_status, "VERIFIED")
        self.assertEqual(self.verify(second).status_code, 201)
        self.assertEqual(self.profile(two).verification_status, "VERIFIED")

    def test_one_confirmed_category_is_not_enough_for_a_field_that_needs_three(self) -> None:
        self.verify(self.researched(definition=self.model_field, value="Retailer"))
        self.assertNotEqual(self.profile(self.model_field).verification_status, "VERIFIED")

    def test_a_list_item_is_confirmed_on_its_own(self) -> None:
        first = self.research(self.tags, "Amazon", supporting_evidence=QUOTE)
        other = self.research(self.tags, "Etsy", supporting_evidence=QUOTE, source_type=SourceType.RETAILER_WEBSITE)
        self.assertEqual(self.verify(first).status_code, 201)
        first.refresh_from_db()
        other.refresh_from_db()
        self.assertIsNotNone(first.superseded_by_id)
        self.assertIsNone(other.superseded_by_id)


class RefusalTests(VerifyClaimTestCase):
    def assert_refused(self, response, status: int, text: str) -> None:
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn(text, self.errors(response))

    def test_only_a_manager_or_admin(self) -> None:
        claim = self.researched()
        self.sign_in_as("admin@example.com")
        self.assertEqual(self.verify(claim).status_code, 201)
        self.sign_in()  # SALES
        self.assertEqual(self.verify(self.researched("Dormant", source_type=SourceType.NEWS_PRESS)).status_code, 403)
        self.sign_out()
        self.assertEqual(self.client.post("/api/v1/evidence/claim/verify/", {}, format="json").status_code, 401)

    def test_a_missing_note_is_a_400_and_nothing_is_written(self) -> None:
        claim = self.researched()
        for payload in ({"claim_id": claim.pk}, {"claim_id": claim.pk, "note": ""}, {"claim_id": 0, "note": "x"}):
            with self.subTest(payload=payload):
                self.assertEqual(self.post("evidence-claim-verify", payload).status_code, 400)
        self.assertEqual(EvidenceClaim.objects.count(), 1)

    def test_unknown_and_restricted_claims_are_404(self) -> None:
        self.assertEqual(self.post("evidence-claim-verify", {"claim_id": 9999, "note": "x"}).status_code, 404)
        hidden = self.researched(source=self.restricted_source())
        self.assertEqual(self.verify(hidden).status_code, 404)

    def test_only_a_current_claim(self) -> None:
        old = self.researched()
        self.research(self.status_field, "Active", source=old.source, supporting_evidence=QUOTE)  # same source again replaces it
        old.refresh_from_db()
        self.assertIsNotNone(old.superseded_by_id)
        self.assert_refused(self.verify(old), 409, "replaced by a newer claim")

    def test_a_claim_in_a_conflict_is_refused(self) -> None:
        first, _ = self.conflict()
        self.assert_refused(self.verify(first), 409, "conflict")

    def test_a_verified_claim_is_not_confirmed_twice(self) -> None:
        claim = self.research(self.status_field, "Active", status=VerificationStatus.VERIFIED)
        self.assert_refused(self.verify(claim), 409, "already verified")

    def test_a_claim_without_a_quote_is_refused(self) -> None:
        claim = self.research(self.status_field, "Active")  # no supporting evidence
        self.assert_refused(self.verify(claim), 409, "quoted line")

    def test_a_persons_own_entry_has_no_source_to_check(self) -> None:
        Company.update(self.company.pk, {"owner_id": self.user.pk})
        self.sign_in()
        entered = self.post("evidence-claim-create", {"company_id": self.company.pk, "field_key": "company.status", "value": "Active"})
        self.assertEqual(entered.status_code, 201, entered.content)
        self.sign_in_as("manager@example.com")
        self.assert_refused(self.post("evidence-claim-verify", {"claim_id": entered.json()["data"]["claimId"], "note": "ok"}),
                            409, "quoted line")

    def test_a_field_that_takes_no_entry_cannot_be_confirmed(self) -> None:
        closed = make_definition("company.closed_field", label="Closed", allow_user_entry=False)
        self.assert_refused(self.verify(self.research(closed, "x", supporting_evidence=QUOTE)), 409, "does not take")

    def test_an_erased_person_is_not_confirmed(self) -> None:
        ErasedPerson.objects.create(name_hash=name_hash("Priya Privatename"), email_hash=email_hash("priya@example.com"), erased_by=self.admin)
        claim = self.researched("Priya Privatename, Buyer")
        self.assert_refused(self.verify(claim), 409, "erased")
        other = self.researched("Active", definition=self.model_field)
        self.assert_refused(self.verify(other, note="mail priya@example.com"), 409, "erased")
        self.assertEqual(EvidenceClaim.objects.filter(entered_by=self.manager).count(), 0)

    def test_the_note_is_not_written_to_the_log(self) -> None:
        claim = self.researched()
        with self.assertLogs(level="DEBUG") as logs:
            self.verify(claim, note="SECRET-NOTE-7731")
        self.assertNotIn("SECRET-NOTE-7731", "\n".join(logs.output))
