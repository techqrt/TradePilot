"""Answers the research found but did not save (real run, Park Life Designs, 2026-12-16), and the free facts read from site links."""

from unittest import mock

from django.test import SimpleTestCase

from tradepilot_apps.research.agents.company import ADDRESS_QUESTION
from tradepilot_apps.dictionary.models.field_definition import DataType
from tradepilot_apps.dictionary.value_validation import validate_field_value
from tradepilot_apps.research.agents.business_model import CHANNELS_QUESTION
from tradepilot_apps.research.agents.company import FACTS_QUESTION
from tradepilot_apps.research.agents.headquarters import parse_headquarters
from tradepilot_apps.research.agents.links import find_checkout, find_facebook_page, find_online_store, find_twitter_page
from tradepilot_apps.research.agents.public_records import iso_date, name_core, profile_url
from tradepilot_apps.research.agents.retail_channel import STORE_QUESTION
from tradepilot_apps.research.agents.search_profile import parse_profile, value_on_page
from tradepilot_apps.research.agents.sourcing import SOURCING_QUESTION
from tradepilot_apps.research.providers.website import FetchedPage
from tradepilot_apps.research.tests.test_keyword_questions import OWN, answer, values

DOMAIN = "parklifedesigns.com"


def pages(*links) -> list[FetchedPage]:
    return [FetchedPage(url=f"https://{DOMAIN}/", host=DOMAIN, title="Home", headings=(), text="", links=tuple((link, "") for link in links),
                        content_hash="h", fetched_at=None, bytes_read=0)]


class LongAnswerTests(SimpleTestCase):
    def test_the_answers_that_were_over_the_old_limits_are_kept(self) -> None:
        store = ("Park Life Designs does not operate its own standalone physical retail stores, instead selling its products online "
                 "and through independent wholesale stockists.")
        self.assertIn("channels.retail_store_presence", values(STORE_QUESTION, (f"Store presence: {store}", 0)))
        online = "Park Life Designs sells its fashion-focused pet products directly to consumers and to retailers online through its site."
        self.assertIn("channels.e_commerce_presence", values(CHANNELS_QUESTION, (f"E-commerce: {online}", 0)))

    def test_a_statement_that_nothing_is_public_is_never_a_value(self) -> None:
        self.assertEqual(values(FACTS_QUESTION, ("Employees: Not publicly disclosed (small boutique manufacturer)", 0),
                                ("Revenue: Not publicly disclosed", 0)), {})


class CountryTests(SimpleTestCase):
    def test_two_countries_in_one_line_are_two_claims(self) -> None:
        found = parse_profile(answer(("Made in: China and India", 0)), SOURCING_QUESTION.slots, OWN)
        self.assertEqual(sorted(item.value for item in found), ["CN", "IN"])

    def test_an_ampersand_splits_too(self) -> None:
        split = SOURCING_QUESTION.slots[0].split
        for name in ("China", "India"):
            self.assertIn(name, split("China & India"))

    def test_a_cited_us_state_says_the_country(self) -> None:
        found = parse_headquarters(answer(("City: New York City", 0), ("State: New York", 0)), "Park Life Designs")
        self.assertEqual((found["company.country"].value, found["company.country"].line), ("US", "State: New York"))

    def test_an_ambiguous_or_foreign_state_says_nothing(self) -> None:
        for state in ("Georgia", "Ontario", "Punjab"):
            with self.subTest(state=state):
                self.assertNotIn("company.country", parse_headquarters(answer((f"State: {state}", 0)), "Park Life Designs"))


class PhoneTests(SimpleTestCase):
    def test_a_bracketed_area_code_is_a_phone_number(self) -> None:
        definition = type("Definition", (), {"data_type": DataType.PHONE, "cardinality": "ONE", "field_key": "people.phone_3"})()
        self.assertEqual(validate_field_value(definition, "(844) 305-0276"), "(844) 305-0276")


class SiteLinkTests(SimpleTestCase):
    def test_social_pages_are_read_and_share_buttons_are_not(self) -> None:
        found = pages("https://www.facebook.com/sharer/sharer.php?u=x", "https://twitter.com/intent/tweet?url=x",
                      "https://www.facebook.com/ParkLifeDesigns/", "https://twitter.com/parklife")
        self.assertEqual(find_facebook_page(found)[0], "https://www.facebook.com/ParkLifeDesigns")
        self.assertEqual(find_twitter_page(found)[0], "https://www.x.com/parklife")
        self.assertIsNone(find_twitter_page(pages("https://twitter.com/intent/tweet")))

    def test_a_cart_link_means_online_selling_and_the_store_is_the_site(self) -> None:
        found = pages(f"https://www.{DOMAIN}/cart")
        self.assertEqual(find_online_store(found, DOMAIN)[0], f"https://www.{DOMAIN}")
        self.assertIsNotNone(find_checkout(found, DOMAIN))
        self.assertIsNone(find_checkout(pages("https://www.chewy.com/cart", f"https://{DOMAIN}/about"), DOMAIN))


class AddressQuestionTests(SimpleTestCase):
    def test_only_a_street_address_is_kept(self):
        slot = ADDRESS_QUESTION.slots[0]
        self.assertEqual(slot.transform("734 Franklin Avenue, Suite 460, Garden City, NY 11530"),
                         "734 Franklin Avenue, Suite 460, Garden City, NY 11530")
        self.assertIsNone(slot.transform("New York City, New York, USA"))


class PublicRecordTests(SimpleTestCase):
    def linkedin(self, url):
        return profile_url(url, ("linkedin.com",), True, "Park Life Designs", DOMAIN)

    def test_the_company_page_is_taken(self):
        self.assertEqual(self.linkedin("https://uk.linkedin.com/company/park-life-designs/?trk=x"),
                         "https://www.linkedin.com/company/park-life-designs")

    def test_a_namesake_or_a_person_is_not_taken(self):
        for url in ("https://nz.linkedin.com/company/parklife_activespace", "https://www.linkedin.com/company/parklifebk",
                    "https://www.linkedin.com/in/park-life-designs", "https://evil.example/company/park-life-designs"):
            with self.subTest(url=url):
                self.assertIsNone(self.linkedin(url))

    def test_an_x_account_is_taken_and_a_share_link_is_not(self):
        self.assertEqual(profile_url("https://twitter.com/ParkLifeDesigns", ("x.com", "twitter.com"), False, "Park Life Designs", DOMAIN),
                         "https://www.x.com/ParkLifeDesigns")
        self.assertIsNone(profile_url("https://twitter.com/intent/tweet", ("x.com", "twitter.com"), False, "Park Life Designs", DOMAIN))

    def test_a_legal_suffix_does_not_change_the_name(self):
        self.assertEqual(name_core("Park Life Designs, LLC"), name_core("Park Life Designs"))

    def test_registry_dates(self):
        self.assertEqual(iso_date("August 13, 2018 (Articles of Organization)"), "2018-08-13")
        self.assertIsNone(iso_date("2018"))


class ValueOnPageTests(SimpleTestCase):
    def on_page(self, value, text="", links=()):
        context = mock.Mock()
        context.resolve_citation.return_value = None
        context.read_page.return_value.page = FetchedPage(url=f"https://{DOMAIN}/pages/contact", host=DOMAIN, title="", headings=(), text=text,
                                                          links=tuple((link, "") for link in links), content_hash="h", fetched_at=None, bytes_read=0)
        return value_on_page(context, f"https://{DOMAIN}/pages/contact", value)

    def test_an_email_in_the_text_or_a_mail_link(self):
        self.assertTrue(self.on_page("care@brand.com", text="Write to Care@brand.com today"))
        self.assertTrue(self.on_page("care@brand.com", links=("mailto:care@brand.com",)))
        self.assertFalse(self.on_page("sales@brand.com", text="Write to care@brand.com"))

    def test_a_phone_in_any_layout_or_a_tel_link(self):
        self.assertTrue(self.on_page("(844) 305-0276", text="Call 844.305.0276 now"))
        self.assertTrue(self.on_page("+1 844 305 0276", links=("tel:+18443050276",)))
        self.assertFalse(self.on_page("(844) 305-0276", text="Call 844.305.9999. Order 8443 050 items"))

    def test_an_unread_page_proves_nothing(self):
        context = mock.Mock()
        context.read_page.return_value.page = None
        self.assertFalse(value_on_page(context, "https://x.example", "care@brand.com"))
