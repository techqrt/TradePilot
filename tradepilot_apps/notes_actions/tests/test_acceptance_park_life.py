from django.urls import NoReverseMatch, reverse

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import EvidenceScope, SourceType, VerificationStatus
from tradepilot_apps.companies.models import ChannelScope, Company, CompanyRelationship, RelationshipType
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition, make_source
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, Note
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.notes_actions.services.suggestion_source import SuggestionDraft
from tradepilot_apps.research.models import ResearchGap
from tradepilot_apps.scoring.models import OpportunityScore, ScoringConfig

RETAILERS = ("Home Depot", "Petco Mexico")


class ParkLifeDesignsAcceptanceTests(EvidenceApiTestCase):
    """The acceptance scenario of the master prompt (Section 10), using only the facts the brief states: a person types
    "Park Life Designs"; the internal statement that it supplies Home Depot and Petco Mexico, offline and online; a
    retailer-website listing; no research yet on manufacturing, importing or sourcing. Everything goes through the
    endpoints and services the product has; no research agent exists yet, so the facts an agent would find are stored the
    way it will store them (`EvidenceIntake`, a gap row)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.retail_presence = make_definition("channels.retail_store_presence", label="Retail / Store Presence", module="SALES_CHANNELS_DISTRIBUTION")
        cls.key_customers = make_definition("channels.key_retail_customers", label="Key Retail Customers", module="SALES_CHANNELS_DISTRIBUTION")
        cls.supplier_type = make_definition("sourcing.current_supplier_type", label="Current Supplier Type", module="SOURCING_PROCUREMENT")

    def setUp(self) -> None:
        super().setUp()
        response = self.post("companies-company-create", {"display_name": "Park Life Designs"})
        self.assertEqual(response.status_code, 201, response.content)
        self.created = response.json()["data"]
        self.park = Company.objects.get(pk=self.created["companyId"])

    # ---- the helpers a research agent will replace ----

    def partners(self) -> list[CompanyRelationship]:
        """The user's statement, stored as one RETAIL_PARTNER row per retailer, in stores and online."""
        return [CompanyRelationship.objects.create(
            company=self.park, related_name=name, relationship_type=RelationshipType.RETAIL_PARTNER,
            channel_scope=ChannelScope.BOTH, verification_status=VerificationStatus.USER_PROVIDED) for name in RETAILERS]

    def listing(self) -> EvidenceClaim:
        """A product listing on a retailer's website: real evidence, but only of an online presence."""
        source = make_source(SourceType.RETAILER_WEBSITE, title="Retailer product page", url="https://retailer.example/park-life-designs")
        return self.research(self.key_customers, "Home Depot", company=self.park, source=source, source_type=SourceType.RETAILER_WEBSITE,
                             status=VerificationStatus.VERIFIED, evidence_scope=EvidenceScope.ONLINE_LISTING)

    def store_visit(self) -> EvidenceClaim:
        """What would prove a physical-store relationship: evidence from a store itself."""
        source = make_source(SourceType.BUSINESS_DOCUMENT, title="Store delivery note", url="https://stores.example/park-life-designs")
        return self.research(self.retail_presence, "Stocked in store", company=self.park, source=source, source_type=SourceType.BUSINESS_DOCUMENT,
                             status=VerificationStatus.VERIFIED, evidence_scope=EvidenceScope.PHYSICAL_STORE)

    def promote(self, relationship: CompanyRelationship) -> None:
        relationship.verification_status = VerificationStatus.VERIFIED
        relationship.save()

    def profile_fields(self) -> dict:
        response = self.get("evidence-profile-get", company_id=self.park.pk)
        self.assertEqual(response.status_code, 200, response.content)
        return {f["fieldKey"]: f for module in response.json()["data"]["modules"] for f in module["fields"]}

    # ---- 1. the input ----

    def test_the_input_creates_an_unresolved_company_with_no_identity_confidence(self) -> None:
        self.assertEqual(self.created["displayName"], "Park Life Designs")
        self.assertEqual(self.created["entityKind"], "UNRESOLVED")
        self.assertIsNone(self.created["identityConfidence"])
        shown = self.get("companies-company-get", company_id=self.park.pk).json()["data"]
        self.assertEqual((shown["entityKind"], shown["identityConfidence"]), ("UNRESOLVED", None))
        # No request can set the confidence; and a person naming the kind (BRAND) does not make the identity confirmed.
        response = self.put("companies-company-update", {"company_id": self.park.pk, "identity_confidence": 99, "entity_kind": "BRAND"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual((response.json()["data"]["entityKind"], response.json()["data"]["identityConfidence"]), ("BRAND", None))
        self.park.refresh_from_db()
        self.assertEqual((self.park.identity_confidence, self.park.identity_resolved_at), (None, None))

    # ---- 2. the internal statement ----

    def test_the_internal_statement_is_user_provided_and_a_flag_cannot_verify_it(self) -> None:
        relationships = self.partners()
        note = self.post("notes-note-create", {
            "company_id": self.park.pk, "content": "Supplies Home Depot and Petco Mexico, in stores and online"})
        self.assertEqual(note.status_code, 201, note.content)
        self.assertEqual(note.json()["data"]["verificationStatus"], "USER_PROVIDED")
        for relationship in relationships:
            self.assertEqual((relationship.relationship_type, relationship.verification_status), ("RETAIL_PARTNER", "USER_PROVIDED"))
        for relationship in relationships:
            with self.subTest(retailer=relationship.related_name), self.assertRaises(BusinessRuleError):
                self.promote(relationship)
        # The same flag over the API, for the note.
        note_id = note.json()["data"]["noteId"]
        self.assertEqual(self.put("notes-note-update", {"note_id": note_id, "verification_status": "VERIFIED"}).status_code, 409)
        self.assertEqual(Note.objects.get(pk=note_id).verification_status, "USER_PROVIDED")
        # An internal note is not evidence: no claim exists and the evidence endpoints show none.
        self.assertFalse(EvidenceClaim.objects.filter(company=self.park).exists())
        self.assertEqual(self.get("evidence-claim-get-all", company_id=self.park.pk).json()["data"]["totalCount"], 0)

    # ---- 3. online listing versus physical store ----

    def test_a_retailer_listing_does_not_prove_a_physical_store(self) -> None:
        relationship = self.partners()[0]
        listing = self.listing()
        self.assertEqual((listing.evidence_scope, listing.source_type), ("ONLINE_LISTING", "RETAILER_WEBSITE"))
        relationship.evidence_claims.add(listing)
        with self.assertRaises(BusinessRuleError) as refused:
            self.promote(relationship)
        self.assertIn("PHYSICAL_STORE", str(refused.exception))
        relationship.refresh_from_db()
        self.assertEqual(relationship.verification_status, "USER_PROVIDED")
        # Only a claim whose scope is PHYSICAL_STORE allows it.
        relationship.evidence_claims.add(self.store_visit())
        self.promote(relationship)
        relationship.refresh_from_db()
        self.assertEqual(relationship.verification_status, "VERIFIED")

    # ---- 4. gaps and the breadth rule ----

    def test_what_nobody_has_researched_is_a_gap_and_the_business_model_needs_three_categories(self) -> None:
        for definition, reason, text in ((self.supplier_type, "UNKNOWN", "Is Park Life Designs a manufacturer, importer or sourcing agent?"),
                                         (self.key_customers, "NEEDS_VERIFICATION", "What is the exact relationship with each retailer?")):
            ResearchGap.objects.create(company=self.park, field_definition=definition, description=text, reason=reason,
                                       recommended_research="Check retailer supplier pages and trade records")
        fields = self.profile_fields()
        self.assertIsNone(fields["sourcing.current_supplier_type"]["value"])
        self.assertIsNone(fields["sourcing.current_supplier_type"]["verificationStatus"])
        listed = self.get("research-gap-get-all", company_id=self.park.pk).json()["data"]["data"]
        self.assertEqual({row["fieldKey"] for row in listed}, {"sourcing.current_supplier_type", "channels.key_retail_customers"})
        self.assertEqual({row["status"] for row in listed}, {"OPEN"})
        self.assertEqual(len(fields["sourcing.current_supplier_type"]["openGaps"]), 1)
        # A business model backed by one category of source is shown, but is not VERIFIED.
        self.research(self.model_field, "Importer", company=self.park, source_type=SourceType.OFFICIAL_COMPANY, status=VerificationStatus.VERIFIED)
        model = self.profile_fields()["company.business_model"]
        self.assertEqual(model["value"], "Importer")
        self.assertNotEqual(model["verificationStatus"], "VERIFIED")
        self.research(self.model_field, "Importer", company=self.park, source_type=SourceType.GOVERNMENT_REGISTRY, status=VerificationStatus.VERIFIED)
        self.assertNotEqual(self.profile_fields()["company.business_model"]["verificationStatus"], "VERIFIED")
        self.research(self.model_field, "Importer", company=self.park, source_type=SourceType.NEWS_PRESS, status=VerificationStatus.VERIFIED)
        self.assertEqual(self.profile_fields()["company.business_model"]["verificationStatus"], "VERIFIED")

    # ---- 5. suggestions ----

    def draft(self, **fields) -> SuggestionDraft:
        values = {"company_id": self.park.pk, "generated_by": "acceptance-source", "evidence_claim_ids": (), **fields}
        return SuggestionDraft(**values)

    def test_an_unresolved_identity_turns_a_pitch_into_a_gap_and_a_verification_stays_a_suggestion(self) -> None:
        pitch = SuggestionIntake.store(self.draft(
            suggestion_type="CONTACT_TO_APPROACH", title="Pitch the buyer", rationale="They supply two big retailers",
            body="Call the buyer this week", dedupe_key="pitch-the-buyer", evidence_claim_ids=(self.listing().pk,)))
        self.assertTrue(pitch.held_back)
        self.assertEqual(pitch.suggestion.suggestion_type, "RESEARCH_GAP")
        self.assertEqual(pitch.suggestion.title, "Resolve identity first: Pitch the buyer")
        self.assertEqual(pitch.suggestion.body, "")
        self.assertEqual(pitch.suggestion.verification_status, "INFERRED")

        verify = SuggestionIntake.store(self.draft(
            suggestion_type="RESEARCH_GAP", title="Verify Home Depot and Petco Mexico physical-store distribution",
            rationale="Only an online listing and a sales statement exist",
            missing_information="No store-level evidence for either retailer", dedupe_key="verify-physical-distribution"))
        suggestion = verify.suggestion
        self.assertEqual((suggestion.verification_status, suggestion.state, suggestion.suggestion_type), ("INFERRED", "SUGGESTED", "RESEARCH_GAP"))
        self.assertTrue(suggestion.missing_information)
        self.assertFalse(Action.objects.exists())  # a suggestion is not an action
        shown = self.get("notes-suggestion-get", suggestion_id=suggestion.pk).json()["data"]
        self.assertEqual((shown["label"], shown["verificationStatus"]), ("Recommendation", "INFERRED"))

        # A person accepts it: exactly one action, owned by that person, and it cannot be accepted twice.
        self.sign_in_as("manager@example.com")
        accepted = self.put("notes-suggestion-accept", {"suggestion_id": suggestion.pk})
        self.assertEqual(accepted.status_code, 200, accepted.content)
        action = Action.objects.get()
        self.assertEqual((action.created_by_id, action.origin, action.action_type, action.company_id),
                         (self.manager.pk, "ACCEPTED_SUGGESTION", "RESEARCH_GAP", self.park.pk))
        self.assertEqual(self.put("notes-suggestion-accept", {"suggestion_id": suggestion.pk}).status_code, 409)
        self.assertEqual(Action.objects.count(), 1)
        self.assertEqual(ActionSuggestion.objects.get(pk=suggestion.pk).decided_by_id, self.manager.pk)

    # ---- 6. no score ----

    def test_there_is_no_opportunity_score_until_a_scoring_config_is_approved(self) -> None:
        self.partners()
        self.listing()
        self.assertFalse(OpportunityScore.objects.exists())
        self.assertFalse(ScoringConfig.objects.exists())
        self.assertIsNone(ScoringConfig.get_active())
        # No API route can create or edit a scoring config (an ADMIN only activates a draft made in the admin site), and
        # asking for a score without an ACTIVE config is refused, so no score appears from the product's side either.
        with self.assertRaises(NoReverseMatch):
            reverse("scoring-config-create")
        self.sign_in_as("admin@example.com")  # the company belongs to the admin
        response = self.post("scoring-score-create", {"company_id": self.company.pk})
        self.assertEqual(response.status_code, 409, response.content)
        self.assertFalse(OpportunityScore.objects.exists())
