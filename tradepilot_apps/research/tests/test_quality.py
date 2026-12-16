"""Each case is a value a real run stored for Apple Inc. on 2026-12-03, or the closest honest value that must still pass."""

import json
from unittest import mock

from django.utils import timezone

from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.tests.helpers import make_page
from tradepilot_apps.research.agents import quality
from tradepilot_apps.research.agents.common import ClaimWriter
from tradepilot_apps.research.agents.extraction import FieldSpec, parse_extraction, parse_list_extraction
from tradepilot_apps.research.agents.people import TEAM_QUESTION
from tradepilot_apps.research.agents.product import PRODUCT_QUESTION, ProductHandler
from tradepilot_apps.research.agents.search_profile import find_profile, parse_profile, Slot
from tradepilot_apps.research.models import ResearchGap, ResearchRun
from tradepilot_apps.research.providers.base import Citation
from tradepilot_apps.research.providers.fake import found
from tradepilot_apps.research.providers.website import FetchedPage
from tradepilot_apps.research.tests.helpers import ResearchTestCase


def page(text):
    return FetchedPage(url="https://acme.example/", host="acme.example", title="Acme", headings=(), text=text, links=(),
                       content_hash="h", fetched_at=timezone.now(), bytes_read=len(text))


def answer(*lines):
    """Each line is (text, site)."""
    pages = tuple((f"https://{site}/p{n}", site) for n, (_, site) in enumerate(lines))
    return found("\n".join(text for text, _ in lines), *pages, supports=tuple((text, (n,)) for n, (text, _) in enumerate(lines)))


class RuleTests(ResearchTestCase):
    def test_button_lines_are_not_facts_and_statements_are(self) -> None:
        for line in ("Find an Apple Store or other retailer near you", "Shop the latest range", "Looking for a dealer?", "Stockists near you"):
            self.assertTrue(quality.is_call_to_action(line), line)
        for line in ("Sells through its own stores and retailers", "Direct online and wholesale", "Designs and markets electronics", "Shopping bags", "Contact lenses",
                     "Order management software", "Shop fittings"):
            self.assertFalse(quality.is_call_to_action(line), line)

    def test_bare_answers_say_nothing(self) -> None:
        self.assertTrue(all(quality.is_bare_answer(v) for v in ("True", "yes.", "No", "Likely")))
        self.assertFalse(quality.is_bare_answer("Uses contract manufacturers"))

    def test_lists_split_outside_brackets_without_leftovers(self) -> None:
        split = quality.split_items
        self.assertEqual(split(" Wearables and accessories (such as Apple Watch, AirPods, and AirTags)"), ["Wearables and accessories"])
        self.assertEqual(split("Digital software, media services, and subscriptions"), ["Digital software", "media services", "subscriptions"])
        self.assertEqual(split("Audio (AirPods, Beats); phones, etc."), ["Audio (AirPods, Beats)", "phones"])
        self.assertEqual(split("and AirTags)"), [])

    def test_a_list_is_not_a_single_category(self) -> None:
        self.assertIsNone(quality.single_category("iPhone, iPad, Apple Watch, Mac, and Apple TV"))
        for value in ("Consumer electronics", "Food, drinks and snacks".replace(",", ""), "Pet beds, pet bowls"):
            self.assertEqual(quality.single_category(value), value)

    def test_user_generated_sites_are_recognised(self) -> None:
        for site in ("reddit.com", "www.scribd.com", "old.reddit.com"):
            self.assertTrue(quality.is_user_generated(site), site)
        for site in ("apple.com", "notreddit.com", "wikipedia.org", ""):
            self.assertFalse(quality.is_user_generated(site), site)


class CitedSearchTests(ResearchTestCase):
    slots = (Slot("oem", "opportunity.oem_opportunity", max_words=25), Slot("also sells", "product.secondary_product_categories", max_words=5, many=True))

    def test_bare_answers_and_button_lines_are_dropped_from_a_search(self) -> None:
        self.assertEqual(parse_profile(answer(("OEM: True", "apple.com"), ("OEM: Visit our partner page", "apple.com")), self.slots, ""), [])

    def test_examples_in_brackets_do_not_become_broken_items(self) -> None:
        line = "Also sells: Wearables and accessories (such as Apple Watch, AirPods, and AirTags)"
        self.assertEqual([item.value for item in parse_profile(answer((line, "apple.com")), self.slots, "")], ["Wearables and accessories"])

    def test_a_user_generated_page_is_never_the_citation(self) -> None:
        self.assertEqual(parse_profile(answer(("OEM: Uses contract manufacturers", "reddit.com")), self.slots, ""), [])
        mixed = found("OEM: Uses contract manufacturers", ("https://reddit.com/a", "reddit.com"), ("https://news.example/b", "news.example"),
                      supports=(("OEM: Uses contract manufacturers", (0, 1)),))
        [item] = parse_profile(mixed, self.slots, "")
        self.assertEqual(item.citation.url, "https://news.example/b")

    def test_the_writer_refuses_a_user_generated_citation_from_any_step(self) -> None:
        definition = make_definition("competition.competitive_situation", owner_type="RESEARCH")
        writer = ClaimWriter(self.company, None, "x")
        self.assertIsNone(writer.claim_from_citation(definition, definition.field_key, "v", Citation("https://reddit.com/x", "reddit.com"), "v", "SOCIAL_CONTENT"))
        self.assertFalse(EvidenceClaim.objects.exists())

    def test_one_person_fills_only_one_buying_role(self) -> None:
        keys = [slot.key for slot in TEAM_QUESTION.slots]
        for key in keys:
            make_definition(key, owner_type="RESEARCH", data_type="URL" if key.endswith("linkedin") else "TEXT")
        lines = ("Buyer: Sabih Khan", "Buyer title: Chief Operating Officer", "Procurement: Sabih Khan", "Quality: Sabih Khan", "Category buyer: Dana Smith")
        reply = answer(*((line, "apple.com") for line in lines))
        run = ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=5, requested_by=self.user)
        context = mock.Mock(run=run, model="m")
        context.ask.return_value = reply
        find_profile(context, self.company, ClaimWriter(self.company, run, "x"), TEAM_QUESTION, "apple.com")
        stored = dict(EvidenceClaim.objects.values_list("field_definition__field_key", "value"))
        self.assertEqual((stored.get("people.buying_sourcing_decision_maker"), stored.get("people.category_buyer")), ("Sabih Khan", "Dana Smith"))
        self.assertNotIn("people.procurement_buyer", stored)
        self.assertNotIn("people.technical_quality_influencer", stored)
        self.assertEqual(ResearchGap.objects.filter(description__contains="same person").count(), 2)


    def test_one_address_or_number_fills_only_one_contact_slot(self) -> None:
        from tradepilot_apps.research.agents.people import CONTACT_QUESTION

        for slot in CONTACT_QUESTION.slots:
            make_definition(slot.key, owner_type="RESEARCH")
        lines = ("Email: help@example.com", "Support email: HELP@example.com", "Sales email: sales@example.com",
                 "Phone: 1-888-963-8944", "Support phone: 1 (888) 963-8944")
        run = ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=5, requested_by=self.user)
        context = mock.Mock(run=run, model="m")
        context.ask.return_value = answer(*((line, "example.com") for line in lines))
        context.resolve_citation.return_value = None
        context.read_page.return_value.page = make_page("https://example.com/contact", text=" ".join(lines))
        find_profile(context, self.company, ClaimWriter(self.company, run, "x"), CONTACT_QUESTION, "example.com")
        stored = dict(EvidenceClaim.objects.values_list("field_definition__field_key", "value"))
        self.assertEqual((stored.get("people.email_1"), stored.get("people.email_2"), stored.get("people.phone_1")),
                         ("help@example.com", "sales@example.com", "1-888-963-8944"))
        self.assertNotIn("people.email_3", stored)
        self.assertNotIn("people.phone_3", stored)
        gaps = ResearchGap.objects.filter(description__contains="same address or number")
        self.assertEqual(sorted(gaps.values_list("field_definition__field_key", flat=True)), ["people.email_3", "people.phone_3"])


class WebsiteTests(ResearchTestCase):
    def reply(self, key, value, quote):
        return json.dumps({key: {"value": value, "page": 1, "quote": quote}})

    def test_a_button_line_from_the_site_is_rejected_so_the_search_can_answer(self) -> None:
        spec = (FieldSpec("channels.distribution_model", "x", cues=("retail",)),)
        line = "Find an Apple Store or other retailer near you"
        self.assertEqual(parse_extraction(self.reply("channels.distribution_model", line, line), [page(line + ".")], spec), {})
        good = "We sell through our own stores and retailers"
        self.assertEqual(len(parse_extraction(self.reply("channels.distribution_model", good, good), [page(good)], spec)), 1)

    def test_a_list_is_not_stored_as_the_main_product_category(self) -> None:
        spec = (ProductHandler.specs[0],)
        listing = "shop everything iPhone, iPad, Apple Watch, Mac, and Apple TV"
        reply = self.reply(spec[0].key, "iPhone, iPad, Apple Watch, Mac, and Apple TV", listing)
        self.assertEqual(parse_extraction(reply, [page(listing)], spec), {})
        self.assertIsNone(PRODUCT_QUESTION.slots[0].transform("iPhone, iPad, Mac"))

    def test_a_site_list_loses_leading_and(self) -> None:
        spec = (FieldSpec("product.product_categories", "x", kind="list"),)
        quote = "We make beds, bowls and toys"
        facts = parse_list_extraction(self.reply(spec[0].key, ["beds", "bowls", "and toys", "etc"], quote), [page(quote)], spec)
        self.assertEqual([f.value for f in facts[spec[0].key]], ["beds", "bowls", "toys"])
