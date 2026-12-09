"""A contact is verified only by evidence: a VERIFIED profile value naming its email or phone."""
from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.companies.models import Contact
from tradepilot_apps.dictionary.models import DataType
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition

QUOTE = "Write to the buyer at the address printed on the contact page"


class ContactVerifyTestCase(EvidenceApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.email_field = make_definition("people.email_1", label="Email 1", data_type=DataType.EMAIL, module="PEOPLE_DECISION_MAKERS")
        cls.buyer_email = make_definition("people.decision_maker_public_email", label="Buyer email", data_type=DataType.EMAIL,
                                          module="PEOPLE_DECISION_MAKERS", min_source_categories=2)
        cls.phone_field = make_definition("people.phone_1", label="Phone 1", data_type=DataType.PHONE, module="PEOPLE_DECISION_MAKERS")

    def setUp(self) -> None:
        super().setUp()
        self.contact = self.make_contact(self.company, email="buyer@example.com", phone="+1 (555) 010-0199")
        self.sign_in_as("manager@example.com")

    def verified_value(self, definition, value, source_type=SourceType.OFFICIAL_COMPANY, **extra) -> EvidenceClaim:
        return self.research(definition, value, source_type=source_type, status=VerificationStatus.VERIFIED, **extra)

    def verify(self, contact=None):
        return self.put("companies-contact-verify", {"contact_id": (contact or self.contact).pk})


class VerifyContactTests(ContactVerifyTestCase):
    def test_a_verified_email_verifies_the_contact_and_links_the_claim(self) -> None:
        claim = self.verified_value(self.email_field, "Buyer@Example.com")
        response = self.verify()
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(data["verificationStatus"], "VERIFIED")
        self.assertIsNotNone(data["lastVerifiedAt"])
        self.assertEqual(list(self.contact.evidence_claims.values_list("claim_id", flat=True)), [claim.pk])

    def test_a_verified_phone_counts_whatever_its_punctuation(self) -> None:
        self.verified_value(self.phone_field, "+1 555 010 0199")
        self.assertEqual(self.verify().json()["data"]["verificationStatus"], "VERIFIED")

    def test_nothing_verified_for_this_person_is_a_409_and_the_contact_is_untouched(self) -> None:
        self.verified_value(self.email_field, "someone.else@example.com")
        self.research(self.phone_field, "+1 555 010 0199")  # not verified
        response = self.verify()
        self.assertEqual(response.status_code, 409, response.content)
        self.assertIn("No verified evidence", self.errors(response))
        self.contact.refresh_from_db()
        self.assertEqual((self.contact.verification_status, self.contact.last_verified_at), ("USER_PROVIDED", None))
        self.assertEqual(self.contact.evidence_claims.count(), 0)

    def test_the_fields_own_source_minimum_still_applies(self) -> None:
        self.contact_email("buyer@example.com")
        self.verified_value(self.buyer_email, "buyer@example.com")  # one category, the field needs two
        self.assertEqual(self.verify().status_code, 409)
        self.verified_value(self.buyer_email, "buyer@example.com", source_type=SourceType.GOVERNMENT_REGISTRY)
        self.assertEqual(self.verify().status_code, 200)
        self.assertEqual(self.contact.evidence_claims.count(), 2)

    def contact_email(self, email: str) -> None:
        Contact.update(self.contact.pk, {"email": email})

    def test_a_value_from_a_restricted_source_is_not_linked(self) -> None:
        self.verified_value(self.email_field, "buyer@example.com", source=self.restricted_source())
        self.assertEqual(self.verify().status_code, 409)

    def test_a_contact_with_neither_email_nor_phone_cannot_be_verified(self) -> None:
        bare = self.make_contact(self.company, name="No Details")
        self.verified_value(self.email_field, "buyer@example.com")
        self.assertEqual(self.verify(bare).status_code, 409)

    def test_another_companys_evidence_does_not_count(self) -> None:
        other = self.make_company("Other Co")
        self.research(self.email_field, "buyer@example.com", company=other, status=VerificationStatus.VERIFIED)
        self.assertEqual(self.verify().status_code, 409)  # the contact belongs to the first company
        self.assertEqual(self.contact.evidence_claims.count(), 0)

    def test_verifying_again_renews_the_date(self) -> None:
        self.verified_value(self.email_field, "buyer@example.com")
        first = self.verify().json()["data"]["lastVerifiedAt"]
        second = self.verify().json()["data"]["lastVerifiedAt"]
        self.assertGreaterEqual(second, first)

    def test_changing_the_email_or_phone_resets_the_badge_but_other_edits_do_not(self) -> None:
        self.verified_value(self.email_field, "buyer@example.com")
        self.verify()
        Contact.update(self.contact.pk, {"job_title": "Head of buying"})
        self.contact.refresh_from_db()
        self.assertEqual(self.contact.verification_status, "VERIFIED")
        Contact.update(self.contact.pk, {"email": "BUYER@example.com "})  # the same address
        self.contact.refresh_from_db()
        self.assertEqual(self.contact.verification_status, "VERIFIED")
        Contact.update(self.contact.pk, {"phone": "+1 555 010 0100"})
        self.contact.refresh_from_db()
        self.assertEqual((self.contact.verification_status, self.contact.last_verified_at), ("USER_PROVIDED", None))

    def test_a_new_email_resets_it_over_the_api_too(self) -> None:
        self.verified_value(self.email_field, "buyer@example.com")
        self.verify()
        response = self.put("companies-contact-update", {"contact_id": self.contact.pk, "email": "new.address@example.com"})
        self.assertEqual(response.json()["data"]["verificationStatus"], "USER_PROVIDED", response.content)


class AccessTests(ContactVerifyTestCase):
    def test_only_a_manager_or_admin(self) -> None:
        self.verified_value(self.email_field, "buyer@example.com")
        self.sign_in()  # SALES
        self.assertEqual(self.verify().status_code, 403)
        self.sign_out()
        self.assertEqual(self.client.put("/api/v1/companies/contact/verify/", {}, format="json").status_code, 401)
        self.sign_in_as("admin@example.com")
        self.assertEqual(self.verify().status_code, 200)

    def test_an_unknown_or_removed_contact_is_404_and_a_bad_id_is_400(self) -> None:
        self.assertEqual(self.put("companies-contact-verify", {"contact_id": 9999}).status_code, 404)
        self.assertEqual(self.put("companies-contact-verify", {"contact_id": 0}).status_code, 400)
        self.assertEqual(self.put("companies-contact-verify", {}).status_code, 400)
        Contact.remove(self.contact.pk)
        self.assertEqual(self.verify().status_code, 404)

    def test_only_put_is_accepted_and_the_address_is_not_logged(self) -> None:
        self.assertEqual(self.client.post("/api/v1/companies/contact/verify/", {"contact_id": 1}, format="json").status_code, 405)
        self.verified_value(self.email_field, "buyer@example.com")
        with self.assertLogs(level="DEBUG") as logs:
            self.verify()
        text = "\n".join(logs.output)
        self.assertNotIn("buyer@example.com", text)
        self.assertNotIn("Pat Example", text)
