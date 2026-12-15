"""Apollo's stored company data is read by the free extraction like a page of the website (owner decision 2026-12-15)."""

import json

from tradepilot_apps.common.models import ProviderCode, QueryOutcome, SourceType
from tradepilot_apps.companies.models import CompanyProviderRecord
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.research.agents import apollo as agent
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, find_profile
from tradepilot_apps.research.models import GapStatus
from tradepilot_apps.research.providers.website import FetchRefused
from tradepilot_apps.research.tests.test_apollo_first import Context
from tradepilot_apps.research.tests.test_profile_steps import HOME, ProfileStepsTestCase

DESCRIPTION = "Park Life Designs is a pet brand that designs and sells its own bowls and treat jars."
ORGANIZATION = {"name": "Park Life Designs", "primary_domain": "parklifedesigns.com", "industry": "consumer goods", "short_description": DESCRIPTION,
                "keywords": ["pet bowls", "treat jars"], "founded_year": 2012, "city": "Austin", "state": "Texas", "country": "United States",
                "publicly_traded_symbol": "", "total_funding_printed": "", "latest_funding_stage": ""}


class ApolloPageTestCase(ProfileStepsTestCase):
    def hold(self, organization=None) -> None:
        CompanyProviderRecord.objects.update_or_create(
            company=self.company, provider_code=ProviderCode.APOLLO, dataset=agent.ORGANIZATION,
            defaults={"payload": {"organization": organization if organization is not None else ORGANIZATION}})

    def reply_from_page(self, **parts):
        body = {"company.business_type": {"value": "pet brand", "page": 1, "quote": "is a pet brand that designs and sells its own bowls"}}
        body.update(parts)
        self.replies["company"] = json.dumps(body)


class ExtractionPageTests(ApolloPageTestCase):
    def test_the_stored_data_becomes_a_page_with_the_text_and_a_known_origin(self) -> None:
        self.hold()
        page = agent.extraction_page(self.company)
        self.assertEqual(page.origin, ProviderCode.APOLLO)
        self.assertIn(f"Description: {DESCRIPTION}", page.text)
        self.assertIn("Keywords: pet bowls, treat jars", page.text)
        self.assertIn("Location: Austin, Texas, United States", page.text)
        self.assertTrue(page.url.startswith("https://api.apollo.io/") and "parklifedesigns.com" in page.url)

    def test_there_is_no_page_without_data_or_when_apollo_is_left_out_or_for_another_company(self) -> None:
        self.assertIsNone(agent.extraction_page(self.company))  # nothing stored
        self.hold({**ORGANIZATION, "name": "Other Brand"})
        self.assertIsNone(agent.extraction_page(self.company))  # another company at the domain
        self.hold()
        self.assertIsNone(agent.extraction_page(self.company, type("Run", (), {"criteria_sources": ["LLM_WEB_SEARCH"]})()))
        self.assertIsNotNone(agent.extraction_page(self.company, type("Run", (), {"criteria_sources": ["APOLLO"]})()))
        self.hold({**ORGANIZATION, "short_description": "", "industry": "", "keywords": [], "founded_year": None, "city": "", "state": "", "country": ""})
        self.assertIsNone(agent.extraction_page(self.company))  # holds nothing to read


class ExtractionFromApolloTests(ApolloPageTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reader.pages = {HOME: FetchRefused("HTTP_4XX", QueryOutcome.RESTRICTED)}  # the website cannot be read
        self.hold()

    def test_a_fact_quoted_from_apollos_text_is_stored_as_apollo_enrichment_by_the_model(self) -> None:
        self.reply_from_page()
        self.go(identity_override_reason="Testing")
        claim = EvidenceClaim.objects.get(company=self.company, field_definition__field_key="company.business_type")
        self.assertEqual((claim.value, claim.source_type, claim.verification_status, claim.is_ai_generated),
                         ("pet brand", SourceType.ENRICHMENT_APOLLO, "UNVERIFIED", True))
        self.assertEqual((claim.source.provider, claim.source.url.startswith("https://api.apollo.io/")), (ProviderCode.APOLLO, True))
        self.assertIn("is a pet brand", claim.supporting_evidence)

    def test_the_text_reaches_the_model_inside_a_page_block(self) -> None:
        self.reply_from_page()
        self.go(identity_override_reason="Testing")
        prompt = next(p for p in self.provider.text_prompts if "company.business_type" in p)
        self.assertIn('<page number="1">', prompt)
        self.assertIn(DESCRIPTION, prompt)

    def test_a_quote_that_is_not_in_apollos_text_is_dropped(self) -> None:
        self.reply_from_page(**{"company.business_type": {"value": "manufacturer", "page": 1, "quote": "is a large manufacturer in Ohio"}})
        self.go(identity_override_reason="Testing")
        self.assertFalse(EvidenceClaim.objects.filter(company=self.company, field_definition__field_key="company.business_type").exists())

    def test_a_field_left_empty_still_says_the_website_could_not_be_read(self) -> None:
        self.reply_from_page()
        self.go(identity_override_reason="Testing")
        gap = self.gaps("company.city").get()
        self.assertEqual(gap.description, "The website could not be read.")
        self.assertEqual(gap.status, GapStatus.OPEN)

    def test_the_paid_question_then_asks_only_for_what_the_page_did_not_answer(self) -> None:
        self.reply_from_page()
        run = self.go(identity_override_reason="Testing")
        question = ProfileQuestion("test.profile", lambda facts: "q", (Slot("type", "company.business_type"), Slot("city", "company.city")))
        context = Context(run)
        from tradepilot_apps.research.agents.common import ClaimWriter
        find_profile(context, self.company, ClaimWriter(self.company, run, ""), question, "parklifedesigns.com")
        self.assertEqual(context.asked, [1])

    def test_without_apollo_data_nothing_changes(self) -> None:
        CompanyProviderRecord.objects.all().delete()
        self.reply_from_page()
        self.go(identity_override_reason="Testing")
        self.assertFalse(EvidenceClaim.objects.filter(source_type=SourceType.ENRICHMENT_APOLLO).exists())
        self.assertFalse([p for p in self.provider.text_prompts if "company.business_type" in p])  # no pages, so no extraction call
