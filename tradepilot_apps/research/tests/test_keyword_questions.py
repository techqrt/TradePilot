from django.test import SimpleTestCase

from tradepilot_apps.research.agents.business_model import BRAND_QUESTION, CHANNELS_QUESTION
from tradepilot_apps.research.agents.company import FACTS_QUESTION, LINKEDIN_QUESTION
from tradepilot_apps.research.agents.sourcing import SIGNAL_QUESTION
from tradepilot_apps.research.agents.news_events import BUYING_QUESTION
from tradepilot_apps.research.agents.retail_channel import STORE_QUESTION
from tradepilot_apps.research.agents.competition import SITUATION_QUESTION
from tradepilot_apps.research.agents.people import ORG_QUESTION
from tradepilot_apps.research.agents.people import CONTACT_QUESTION, TEAM_QUESTION
from tradepilot_apps.research.agents.product import MORE_PRODUCT_QUESTION
from tradepilot_apps.research.agents.search_profile import parse_profile
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.tests.test_market_steps import answer

OWN = "example.com"


def values(question, *lines):
    return {item.key: item.value for item in parse_profile(answer(*lines), question.slots, OWN)}


class KeywordQuestionTests(SimpleTestCase):
    def test_every_question_names_the_company_and_its_keywords(self) -> None:
        facts = PublicCompanyFacts(name="Acme Goods", aliases=(), domain="example.com", country_code=None)
        for question, words in ((FACTS_QUESTION, ("employees", "revenue")), (CONTACT_QUESTION, ("email", "phone")),
                                (TEAM_QUESTION, ("buying", "sourcing")), (BRAND_QUESTION, ("sustainability",)),
                                (CHANNELS_QUESTION, ("ship",)), (LINKEDIN_QUESTION, ("linkedin",)), (SIGNAL_QUESTION, ("suppliers",)), (MORE_PRODUCT_QUESTION, ("seasonal",))):
            prompt = question.prompt(facts)
            self.assertIn("Acme Goods", prompt)
            for word in words:
                self.assertIn(word, prompt.casefold())

    def test_size_revenue_and_status_are_kept_as_written(self) -> None:
        found = values(FACTS_QUESTION, ("Employees: 200-500", 0), ("Revenue: about $20 million (2024)", 0), ("Status: private", 0))
        self.assertEqual(found, {"company.estimated_company_size": "200-500", "company.estimated_annual_revenue": "about $20 million (2024)",
                                 "company.status": "private"})

    def test_an_email_must_look_like_one_and_a_phone_must_have_digits(self) -> None:
        self.assertEqual(values(CONTACT_QUESTION, ("Email: Sales@Example.com", 0), ("Phone: +1 (555) 010-2030", 0)),
                         {"people.email_1": "sales@example.com", "people.phone_1": "+1 (555) 010-2030"})
        self.assertEqual(values(CONTACT_QUESTION, ("Email: not available", 0), ("Phone: see website", 0)), {})
        self.assertEqual(values(CONTACT_QUESTION, ("Email: a@b", 0), ("Phone: 12", 0)), {})

    def test_a_named_person_must_look_like_a_person(self) -> None:
        found = values(TEAM_QUESTION, ("Executive: Jane Doe", 0), ("Executive title: Founder and CEO", 0), ("Buyer: Head of Purchasing", 0))
        self.assertEqual(found, {"people.executive_decision_maker": "Jane Doe", "people.executive_role": "Founder and CEO"})

    def test_sales_channels_and_countries_are_one_claim_each(self) -> None:
        found = parse_profile(answer(("Sales channel: own website, wholesale", 0), ("Ships to: United States", 0), ("Ships to: Canada", 0)),
                              CHANNELS_QUESTION.slots, OWN)
        self.assertEqual(sorted((i.key, i.value) for i in found),
                         [("channels.major_sales_channels", "own website"), ("channels.major_sales_channels", "wholesale"),
                          ("geo.countries_served", "Canada"), ("geo.countries_served", "United States")])

    def test_a_linkedin_address_must_be_the_right_kind_of_page(self) -> None:
        self.assertEqual(values(LINKEDIN_QUESTION, ("LinkedIn: https://www.linkedin.com/company/allbirds/", 0)),
                         {"digital.company_linkedin_page": "https://linkedin.com/company/allbirds"})
        self.assertEqual(values(LINKEDIN_QUESTION, ("LinkedIn: https://www.linkedin.com/in/someone", 0)), {})
        self.assertEqual(values(LINKEDIN_QUESTION, ("LinkedIn: https://evil.example/linkedin.com/company/x", 0)), {})
        self.assertEqual(values(LINKEDIN_QUESTION, ("LinkedIn: https://notlinkedin.com/company/x", 0)), {})

    def test_an_executive_profile_needs_an_in_path_and_more_contacts_have_their_own_fields(self) -> None:
        found = values(TEAM_QUESTION, ("Executive LinkedIn: https://linkedin.com/in/jane-doe", 0), ("Procurement: Sam Lee", 0), ("Quality: Not public", 0))
        self.assertEqual(found, {"people.executive_linkedin": "https://linkedin.com/in/jane-doe", "people.procurement_buyer": "Sam Lee"})
        found = values(CONTACT_QUESTION, ("Sales email: sales@example.com", 0), ("Support phone: 1-800-555-0100", 0), ("Contact person: Pat Kim", 0))
        self.assertEqual(found, {"people.email_2": "sales@example.com", "people.phone_3": "1-800-555-0100", "people.contact_person": "Pat Kim"})

    def test_numbers_are_kept_as_digits_and_text_without_a_number_is_dropped(self) -> None:
        self.assertEqual(values(STORE_QUESTION, ("Stores: about 1,250 stores", 0), ("Store presence: United States and Japan", 0)),
                         {"channels.number_of_stores": "1250", "channels.retail_store_presence": "United States and Japan"})
        self.assertEqual(values(STORE_QUESTION, ("Stores: several", 0)), {})
        self.assertEqual(values(BUYING_QUESTION, ("Minimum order: 500 units", 0), ("Challenge: tariffs raised costs", 0), ("Timing: spring 2027 line", 0)),
                         {"opportunity.expected_moq": "500", "opportunity.key_customer_pain_point": "tariffs raised costs",
                          "opportunity.urgency_buying_timing": "spring 2027 line"})
        self.assertEqual(values(ORG_QUESTION, ("Finance: Jo Park", 0), ("Procurement team: 12 people", 0), ("Approver: the board", 0)),
                         {"people.economic_buyer": "Jo Park", "people.procurement_team_size": "12"})
        self.assertEqual(values(SITUATION_QUESTION, ("Competitive position: A leader in wool shoes.", 0)),
                         {"competition.competitive_situation": "A leader in wool shoes"})
