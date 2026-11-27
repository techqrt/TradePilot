import json
import logging

from django.test import SimpleTestCase

from tradepilot_apps.common.models import AgentType, QueryOutcome, SourceType
from tradepilot_apps.dictionary.models import Cardinality, DataType
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.agents.company import COMPANY_QUESTION
from tradepilot_apps.research.agents.business_model import MODEL_QUESTION
from tradepilot_apps.research.agents.competition import build_competition_prompt, build_competition_retry_prompt
from tradepilot_apps.research.agents.headquarters import build_headquarters_prompt, build_headquarters_retry_prompt
from tradepilot_apps.research.agents.news_events import build_news_prompt, build_news_retry_prompt
from tradepilot_apps.research.agents.product import PRODUCT_QUESTION
from tradepilot_apps.research.agents.retail_channel import MARKETPLACES, B2B_MARKETPLACES, build_retail_prompt, build_retail_retry_prompt
from tradepilot_apps.research.agents.search_profile import Slot, parse_profile
from tradepilot_apps.research.agents.sourcing import SOURCING_QUESTION
from tradepilot_apps.research.agents.staff_lists import build_staff_search_prompt, build_staff_search_retry_prompt
from tradepilot_apps.research.agents.trade_fairs import build_trade_fair_prompt, build_trade_fair_retry_prompt
from tradepilot_apps.research.models import GapReason, ProviderCallLog
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer, Support
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.services.handlers import SEARCH_NUDGE, StepHandler, StepResult
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.tests.helpers import ResearchTestCase, make_page
from tradepilot_apps.research.tests.test_market_steps import CHEWY, FAIRE, MarketTestCase, answer
from tradepilot_apps.research.tests.test_profile_steps import ProfileStepsTestCase, company_reply, model_reply, site_home
from tradepilot_apps.research.tests.test_identity import HOME

FACTS = PublicCompanyFacts("Park Life Designs", (), "parklifedesigns.com", "US")
OWN_SITE = "parklifedesigns.com"
NO_SEARCH = GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model", tokens_in=10, tokens_out=5)


def searched(text: str = "x") -> GroundedAnswer:
    return GroundedAnswer(outcome=QueryOutcome.FOUND, text=text, citations=(Citation("https://r.example/p", "wikipedia.org"),), supports=(),
                          search_queries=("q",), model="fake-model", tokens_in=10, tokens_out=5)


class AskingHandler(StepHandler):
    """Asks one question the way a step does, and keeps what came back."""

    agent_type = AgentType.IDENTITY

    def __init__(self, retry_prompt=None) -> None:
        self.retry_prompt, self.answer, self.error = retry_prompt, None, None

    def run(self, context) -> StepResult:
        self.answer = context.ask("first wording", label="test.question", retry_prompt=self.retry_prompt)
        return StepResult()


class RetryBehaviourTests(ResearchTestCase):
    def ask(self, *answers, retry="second wording", **config):
        from tradepilot_apps.research.services.handlers import HANDLERS

        if config:
            self.configure(**config)
        handler = AskingHandler(retry)
        HANDLERS[AgentType.IDENTITY] = handler
        self.provider._respond = None
        self.provider._answers = list(answers)
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        self.deliver_all()
        run.refresh_from_db()
        return handler, run

    def test_a_question_that_searched_is_not_asked_again(self) -> None:
        handler, run = self.ask(searched("one"), searched("two"))
        self.assertEqual((handler.answer.text, self.provider.prompts, run.queries_used), ("one", ["first wording"], 1))

    def test_a_question_that_ran_no_search_is_asked_once_more_with_the_other_wording(self) -> None:
        handler, run = self.ask(NO_SEARCH, searched("two"))
        self.assertEqual((handler.answer.text, self.provider.prompts, run.queries_used), ("two", ["first wording", "second wording"], 2))
        self.assertEqual(list(ProviderCallLog.objects.order_by("call_id").values_list("prompt_label", flat=True)), ["test.question", "test.question.retry"])

    def test_if_no_wording_searches_the_first_answer_is_kept(self) -> None:
        first = GroundedAnswer(outcome=QueryOutcome.FOUND, text="from memory", model="fake-model")
        handler, _ = self.ask(first, NO_SEARCH)
        self.assertEqual((handler.answer.text, len(self.provider.prompts)), ("from memory", 4))

    def test_it_asks_at_most_four_times_never_in_an_open_loop(self) -> None:
        self.ask(NO_SEARCH, NO_SEARCH, NO_SEARCH, NO_SEARCH, NO_SEARCH, NO_SEARCH)
        self.assertEqual(len(self.provider.prompts), 4)

    def test_the_wordings_escalate_and_the_first_that_searches_wins(self) -> None:
        handler, run = self.ask(NO_SEARCH, NO_SEARCH, searched("three"))
        self.assertEqual((handler.answer.text, run.queries_used), ("three", 3))
        self.assertEqual(self.provider.prompts[:2], ["first wording", "second wording"])
        self.assertEqual(self.provider.prompts[2], "second wording" + SEARCH_NUDGE)  # the question stays first, the instruction comes after
        self.assertEqual(list(ProviderCallLog.objects.order_by("call_id").values_list("prompt_label", flat=True)),
                         ["test.question", "test.question.retry", "test.question.nudge"])

    def test_without_a_retry_wording_the_nudged_question_is_tried(self) -> None:
        handler, _ = self.ask(NO_SEARCH, searched("two"), retry=None)
        self.assertEqual((handler.answer.outcome, len(self.provider.prompts)), (QueryOutcome.FOUND, 2))
        self.assertEqual(self.provider.prompts[1], "first wording" + SEARCH_NUDGE)

    def test_a_failure_of_the_first_call_is_not_retried(self) -> None:
        _, run = self.ask(GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, model="fake-model"), searched("two"))
        self.assertEqual(len(self.provider.prompts), 1)
        self.assertNotEqual(run.status, "STOPPED_THRESHOLDS_MET")

    def test_a_retry_that_fails_never_fails_the_step(self) -> None:
        handler, run = self.ask(NO_SEARCH, GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, model="fake-model"))
        self.assertEqual((handler.answer.outcome, run.status), (QueryOutcome.NO_MATCH, "STOPPED_THRESHOLDS_MET"))

    def test_with_no_search_left_the_retry_is_skipped_and_the_first_answer_returned(self) -> None:
        handler, run = self.ask(NO_SEARCH, searched("two"), max_grounded_calls_per_run=1)
        self.assertEqual((handler.answer.outcome, len(self.provider.prompts), run.status), (QueryOutcome.NO_MATCH, 1, "STOPPED_THRESHOLDS_MET"))

    def test_with_the_total_budget_spent_the_retry_is_skipped_too(self) -> None:
        handler, run = self.ask(NO_SEARCH, searched("two"), max_source_queries_per_run=1)
        self.assertEqual((handler.answer.outcome, len(self.provider.prompts), run.status), (QueryOutcome.NO_MATCH, 1, "STOPPED_THRESHOLDS_MET"))

    def test_a_search_that_ran_but_found_nothing_is_not_retried(self) -> None:
        empty = GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model", search_queries=("q",))
        self.ask(empty, searched("two"))
        self.assertEqual(len(self.provider.prompts), 1)


class RetryWordingTests(SimpleTestCase):
    """The second wording of each question: short and plain (measured 15 searches in 18 tries, against about a third for the long one)."""

    PAIRS = (
        (build_news_prompt, build_news_retry_prompt, ("Launch:", "New stores:", "contains the company's name")),
        (build_trade_fair_prompt, build_trade_fair_retry_prompt, ("`Trade fair:`", "the year")),
        (build_retail_prompt, build_retail_retry_prompt, ("`online and in stores`", "seller's name")),
        (build_competition_prompt, build_competition_retry_prompt, ("brand name per bullet", "Do not list Park Life Designs itself")),
        (build_headquarters_prompt, build_headquarters_retry_prompt, ("`City:`", "`LinkedIn:`")),
        (build_staff_search_prompt, build_staff_search_retry_prompt, ("one bullet per page or document",)),
    )

    def test_each_retry_is_a_different_shorter_question_with_the_format_the_parser_needs(self) -> None:
        for first, retry, markers in self.PAIRS:
            with self.subTest(retry=retry.__name__):
                short, long = retry(FACTS), first(FACTS)
                self.assertNotEqual(short, long)
                self.assertLess(len(short), len(long))
                self.assertIn("Park Life Designs (parklifedesigns.com)", short)
                self.assertTrue(short.rstrip().endswith((".", "`", "?")))
                self.assertNotIn("Reply with ONE", short)
                for marker in markers:
                    self.assertIn(marker, short)


class MarketplaceFilingTests(MarketTestCase):
    def test_a_b2b_marketplace_is_filed_as_a_marketplace_not_a_retail_customer(self) -> None:
        self.provider._respond = lambda prompt: answer(("IndiaMART: online", 0), ("Chewy: online", 1), ("TradeIndia: online", 2),
                                                       pages=(("indiamart.com", "https://r.example/im"), ("chewy.com", CHEWY), ("tradeindia.com", "https://r.example/ti")))
        self.full_run()
        marketplaces = sorted(c.value[0] for c in self.claims("channels.marketplaces"))
        self.assertEqual(marketplaces, ["IndiaMART", "TradeIndia"])
        self.assertEqual([c.value[0] for c in self.claims("channels.key_retail_customers")], ["Chewy"])
        self.assertEqual({c.source_type for c in self.claims("channels.marketplaces")}, {SourceType.B2B_DIRECTORY})
        self.assertEqual(self.claims("channels.key_retail_customers")[0].source_type, SourceType.RETAILER_WEBSITE)

    def test_the_marketplace_lists_hold_the_b2b_names_with_hyphens_removed(self) -> None:
        for name in ("indiamart", "tradeindia", "exportersindia", "alibaba", "madeinchina", "globalsources", "thomasnet"):
            self.assertIn(name, B2B_MARKETPLACES)
            self.assertIn(name, MARKETPLACES)
        self.assertTrue({"amazon", "etsy", "ebay"} <= MARKETPLACES)
        self.assertNotIn("amazon", B2B_MARKETPLACES)

    def test_a_marketplace_is_found_by_the_cited_site_when_the_name_differs(self) -> None:
        self.provider._respond = lambda prompt: answer(("India Mart Online: online", 0), ("Made in China Online: online", 1),
                                                       pages=(("indiamart.com", "https://r.example/im"), ("made-in-china.com", "https://r.example/mic")))
        self.full_run()
        self.assertEqual(sorted(c.value[0] for c in self.claims("channels.marketplaces")), ["India Mart Online", "Made in China Online"])
        self.assertEqual(self.claims("channels.key_retail_customers"), [])
        self.assertEqual({c.source_type for c in self.claims("channels.marketplaces")}, {SourceType.B2B_DIRECTORY})

    def test_a_hyphenated_marketplace_site_is_recognised(self) -> None:
        self.provider._respond = lambda prompt: answer(("Made-in-China: online", 0), pages=(("made-in-china.com", "https://r.example/mic"),))
        self.full_run()
        self.assertEqual([c.value[0] for c in self.claims("channels.marketplaces")], ["Made-in-China"])


class RetryWiringTests(MarketTestCase):
    """Every search step asks its second wording when the first ran no search, and uses what that finds."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        many = {"data_type": DataType.LIST, "cardinality": Cardinality.MANY}
        for key in ("events.recent_product_launches", "events.recent_expansion", "events.recent_trade_fairs", "competition.main_competitor_brands"):
            cls.defs[key] = make_definition(key, **many)
        for key in ("events.buying_trigger", "events.evidence_of_buying_trigger", "competition.competitive_situation"):
            cls.defs[key] = make_definition(key)

    def setUp(self) -> None:
        super().setUp()
        from tradepilot_apps.research.agents.competition import CompetitionHandler
        from tradepilot_apps.research.agents.news_events import NewsEventsHandler
        from tradepilot_apps.research.agents.trade_fairs import TradeFairHandler
        from tradepilot_apps.research.services.handlers import register

        for handler in (NewsEventsHandler(), TradeFairHandler(), CompetitionHandler()):
            register(handler)
        pages = (("newsdaily.example", "https://r.example/news"),)
        self.retry_answers = {
            "What news has been published": answer(("Launch: Park Life Designs launches a slow feeder bowl", 0), pages=pages),
            "Has Park Life Designs": answer(("Trade fair: Park Life Designs exhibits at Atlanta Pet Expo, Atlanta, 2026", 0), pages=pages),
            "Where are the products": answer(("Chewy: online", 0), pages=(("chewy.com", CHEWY),)),
            "Who are the competitors": answer(("Bowl Brand", 0), pages=pages),
        }

        def respond(prompt: str) -> GroundedAnswer:
            for marker, retry_answer in self.retry_answers.items():
                if marker in prompt:
                    return retry_answer
            return NO_SEARCH  # the first wording: the model answers from memory and runs no search

        self.provider._respond = respond

    def test_each_step_uses_the_answer_of_its_second_wording(self) -> None:
        self.full_run()
        self.assertEqual([c.value for c in self.claims("events.recent_product_launches")], [["Park Life Designs launches a slow feeder bowl"]])
        self.assertEqual(len(self.claims("events.recent_trade_fairs")), 1)
        self.assertEqual([c.value[0] for c in self.claims("channels.key_retail_customers")], ["Chewy"])
        self.assertEqual([c.value[0] for c in self.claims("competition.main_competitor_brands")], ["Bowl Brand"])

    def test_the_cost_report_shows_which_question_was_the_retry(self) -> None:
        self.full_run()
        labels = set(ProviderCallLog.objects.values_list("prompt_label", flat=True))
        for base in ("news.find_events", "tradefair.find_events", "retail.find_retailers", "competition.find_competitors"):
            self.assertIn(base, labels)
            self.assertIn(base + ".retry", labels)

    def test_when_the_first_wording_searched_nothing_is_asked_twice(self) -> None:
        searched_first = {marker: ans for marker, ans in self.retry_answers.items()}
        self.provider._respond = lambda prompt: next((ans for marker, ans in searched_first.items() if marker in prompt), answer(("Chewy: online", 0), pages=(("chewy.com", CHEWY),)))
        self.full_run()
        self.assertFalse(ProviderCallLog.objects.filter(prompt_label__endswith=".retry").exists())


class ParseProfileTests(SimpleTestCase):
    SLOTS = (Slot("business type", "company.business_type", max_words=8), Slot("online store", "digital.online_store_url", url=True),
             Slot("product category", "product.product_categories", max_words=5, many=True))
    PAGES = (("wikipedia.org", "https://r.example/wiki"), ("craft.co", "https://r.example/craft"))

    def parse(self, *lines, slots=None):
        return parse_profile(answer(*lines, pages=self.PAGES), slots or self.SLOTS, OWN_SITE)

    def test_the_sourcing_question_gives_country_codes_a_supplier_type_and_certifications(self) -> None:
        items = self.parse(("Made in: India, Vietnam", 0), ("Production: Makes its own products in its own factory", 1),
                           ("Certifications: OEKO-TEX, ISO 9001", 0), ("Made in: Atlantis", 0), slots=SOURCING_QUESTION.slots)
        self.assertEqual([(item.key, item.value) for item in items],
                         [("sourcing.sourcing_countries", "IN"), ("sourcing.sourcing_countries", "VN"),
                          ("sourcing.current_supplier_type", "Makes its own products in its own factory"),
                          ("sourcing.certifications_compliance_requirements", "OEKO-TEX"), ("sourcing.certifications_compliance_requirements", "ISO 9001")])

    def test_a_labelled_line_tied_to_a_cited_page_gives_its_field(self) -> None:
        [item] = self.parse(("Business type: Manufacturer and exporter of home textiles", 1), slots=self.SLOTS[:1])
        self.assertEqual((item.key, item.value, item.citation.domain), ("company.business_type", "Manufacturer and exporter of home textiles", "craft.co"))

    def test_only_the_first_acceptable_line_of_a_single_slot_is_kept(self) -> None:
        items = self.parse(("Business type: Manufacturer", 0), ("Business type: Retailer", 1), slots=self.SLOTS[:1])
        self.assertEqual([item.value for item in items], ["Manufacturer"])

    def test_too_long_empty_or_unknown_values_are_refused(self) -> None:
        for value in ("a b c d e f g h i", "unknown", "N/A", "", "see http://example.com/x"):
            self.assertEqual(self.parse((f"Business type: {value}", 0), slots=self.SLOTS[:1]), [], value)

    def test_a_line_with_no_support_or_no_label_or_an_unknown_label_is_not_evidence(self) -> None:
        nothing = GroundedAnswer(outcome=QueryOutcome.FOUND, text="Business type: Manufacturer", citations=(), supports=(), model="m")
        self.assertEqual(parse_profile(nothing, self.SLOTS, OWN_SITE), [])
        self.assertEqual(self.parse(("Manufacturer", 0), ("Industry: Textiles", 0)), [])

    def test_a_line_whose_support_points_at_no_cited_page_is_skipped_not_raised(self) -> None:
        text = "Business type: Manufacturer"
        for pointers in ((), (7,)):
            dangling = GroundedAnswer(outcome=QueryOutcome.FOUND, text=text, citations=(Citation("https://r.example/p", "wikipedia.org"),),
                                      supports=(Support(text, pointers),), model="m")
            self.assertEqual(parse_profile(dangling, self.SLOTS[:1], OWN_SITE), [], pointers)

    def test_an_address_is_stored_without_a_trailing_slash(self) -> None:
        for given in ("https://parklifedesigns.com/", "parklifedesigns.com", "https://parklifedesigns.com/shop/"):
            [item] = self.parse((f"Online store: {given}", 0), slots=self.SLOTS[1:2])
            self.assertFalse(item.value.endswith("/"), given)
        self.assertEqual(self.parse(("Online store: https://parklifedesigns.com/", 0), slots=self.SLOTS[1:2])[0].value, "https://parklifedesigns.com")

    def test_an_online_store_must_be_an_address_on_the_companys_own_site(self) -> None:
        for good in ("https://parklifedesigns.com/shop", "shop.parklifedesigns.com", "https://www.parklifedesigns.com/?utm=x"):
            [item] = self.parse((f"Online store: {good}", 0), slots=self.SLOTS[1:2])
            self.assertTrue(item.value.startswith("https://"), good)
            self.assertNotIn("?", item.value)
        for bad in ("https://other.example/shop", "https://parklifedesigns.com.evil.example/", "javascript:alert(1)", "ftp://parklifedesigns.com/", "no store"):
            self.assertEqual(self.parse((f"Online store: {bad}", 0), slots=self.SLOTS[1:2]), [], bad)

    def test_a_many_slot_takes_bullets_and_comma_lists_up_to_ten_without_repeats(self) -> None:
        items = self.parse(("Product category: Rugs, Cushions; Throws", 0), ("Product category: rugs", 0), ("Product category: Curtains", 1), slots=self.SLOTS[2:])
        self.assertEqual([item.value for item in items], ["Rugs", "Cushions", "Throws", "Curtains"])
        many = tuple((f"Product category: Thing{n}", 0) for n in range(15))
        self.assertEqual(len(self.parse(*many, slots=self.SLOTS[2:])), 10)

    def test_the_transform_can_drop_an_item(self) -> None:
        slot = Slot("product category", "product.product_categories", many=True, transform=lambda value: None if value == "Women's" else value)
        self.assertEqual([i.value for i in self.parse(("Product category: Women's, Rugs", 0), slots=(slot,))], ["Rugs"])

    def test_markdown_bullets_and_bold_labels_are_cleaned(self) -> None:
        [item] = self.parse(("* **Business type:** Brand.", 0), slots=self.SLOTS[:1])
        self.assertEqual(item.value, "Brand")


EMPTY_HOME = make_page(HOME, title="Park Life Designs | Ethical Artistry", text="", links=())


class ProfileSearchStepTests(ProfileStepsTestCase):
    """The site says nothing (a page built with JavaScript): each step asks its cited question."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        many = {"data_type": DataType.LIST, "cardinality": Cardinality.MANY}
        cls.defs["product.primary_product_category"] = make_definition("product.primary_product_category")
        cls.defs["product.product_categories"] = make_definition("product.product_categories", **many)

    def setUp(self) -> None:
        super().setUp()
        from tradepilot_apps.research.agents.product import ProductHandler
        from tradepilot_apps.research.services.handlers import HANDLERS

        HANDLERS[AgentType.PRODUCT] = ProductHandler()
        self.reader.pages[HOME] = EMPTY_HOME
        nothing = json.dumps({"company.corporate_office_address": None, "company.city": None, "company.state_province": None, "company.business_type": None})
        self.replies.update({"company": nothing, "model": json.dumps({}), "product": json.dumps({})})
        self.provider._respond_text = lambda prompt: __import__("tradepilot_apps.research.providers.fake", fromlist=["text"]).text(
            self.replies["company" if "company.city" in prompt else "model" if "company.business_model" in prompt else
                         "product" if "product.primary_product_category" in prompt else "identity"])
        pages = (("wikipedia.org", "https://r.example/wiki"), ("craft.co", "https://r.example/craft"))
        self.found = {
            "What kind of business": answer(("Business type: Manufacturer and exporter of home textiles", 1), ("Online store: https://parklifedesigns.com/shop", 0), pages=pages),
            "run its business": answer(("Business model: Makes and exports its own brand", 1), ("Distribution: Through retailers and marketplaces", 1),
                                                     ("Own brand: Sells under its own brand", 0), pages=pages),
            "make or sell": answer(("Main product: Home textiles", 0), ("Product category: Rugs, Cushions, Throws", 1),
                                                       ("Product category: Women's", 1), pages=pages),
        }
        self.provider._respond = lambda prompt: next((ans for marker, ans in self.found.items() if marker in prompt),
                                                     GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model", search_queries=("q",)))

    def run_all(self):
        from tradepilot_apps.research.agents.company import CompanyHandler  # noqa: F401

        return self.go(identity_override_reason="Testing")

    def test_what_the_site_did_not_say_comes_from_cited_pages(self) -> None:
        self.run_all()
        kind = self.claims("company.business_type")[0]
        self.assertEqual((kind.value, kind.source.url, kind.source_type, kind.verification_status, kind.is_ai_generated, kind.supporting_evidence),
                         ("Manufacturer and exporter of home textiles", "https://r.example/craft", SourceType.B2B_DIRECTORY, "UNVERIFIED", True,
                          "Business type: Manufacturer and exporter of home textiles"))
        self.assertEqual(self.claims("digital.online_store_url")[0].value, "https://parklifedesigns.com/shop")
        self.assertEqual(self.claims("company.business_model")[0].value, "Makes and exports its own brand")
        self.assertEqual(self.claims("channels.distribution_model")[0].value, "Through retailers and marketplaces")
        self.assertEqual(self.claims("brand.private_label_own_brand")[0].value, "Sells under its own brand")
        self.assertEqual(self.claims("product.primary_product_category")[0].value, "Home textiles")
        self.assertEqual(sorted(c.value[0] for c in self.claims("product.product_categories")), ["Cushions", "Rugs", "Throws"])  # "Women's" is a menu word

    def test_the_gaps_the_site_left_are_closed_by_those_claims(self) -> None:
        self.run_all()
        for key in ("company.business_type", "company.business_model", "product.primary_product_category", "digital.online_store_url"):
            self.assertEqual(self.gaps(key).count(), 0, key)

    def test_each_question_is_one_labelled_search(self) -> None:
        self.run_all()
        for label in ("company.find_profile", "business_model.find_profile", "product.find_profile"):
            row = ProviderCallLog.objects.get(prompt_label=label)
            self.assertEqual((row.kind, row.searches), ("SEARCH", 1), label)

    def test_a_fact_the_site_already_gave_is_not_replaced(self) -> None:
        self.reader.pages[HOME] = site_home()
        self.replies["company"] = company_reply()
        self.replies["model"] = model_reply()
        self.run_all()
        self.assertEqual(self.claims("company.business_type")[0].source.url, HOME)
        self.assertEqual(len(self.claims("company.business_type")), 1)
        self.assertEqual(self.claims("company.business_model")[0].source.url, HOME)

    def test_the_question_is_asked_when_only_one_field_is_missing_and_stores_only_that_one(self) -> None:
        self.reader.pages[HOME] = site_home(links=())  # no shop link: the online store stays empty, the type is answered by the site
        self.replies["company"] = company_reply()
        self.run_all()
        self.assertEqual(len(self.claims("company.business_type")), 1)
        self.assertEqual(self.claims("company.business_type")[0].source.url, HOME)
        self.assertEqual(self.claims("digital.online_store_url")[0].source.url, "https://r.example/wiki")

    def test_when_every_field_of_a_step_is_answered_by_the_site_no_question_is_asked(self) -> None:
        self.reader.pages[HOME] = site_home()
        self.replies["company"] = company_reply()
        self.run_all()
        self.assertFalse(ProviderCallLog.objects.filter(prompt_label="company.find_profile").exists())

    def test_with_no_cited_page_nothing_is_stored_and_the_gaps_stay(self) -> None:
        self.found.clear()
        self.run_all()
        self.assertEqual(self.claims("company.business_type"), [])
        self.assertEqual(self.gaps("company.business_type").get().reason, GapReason.UNKNOWN)

    def test_with_no_search_left_the_steps_still_finish(self) -> None:
        self.configure(max_grounded_calls_per_run=0)
        run = self.run_all()
        self.assertEqual(run.status, "STOPPED_THRESHOLDS_MET")
        self.assertEqual(self.claims("product.product_categories"), [])

    def test_an_online_store_on_another_site_is_not_stored(self) -> None:
        self.found["What kind of business"] = answer(("Online store: https://other.example/shop", 0), pages=(("wikipedia.org", "https://r.example/wiki"),))
        self.run_all()
        self.assertEqual(self.claims("digital.online_store_url"), [])

    def test_no_company_text_from_the_answers_reaches_the_log(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logged:
            self.run_all()
        log = "\n".join(logged.output)
        for private in ("home textiles", "Sells under its own brand", "parklifedesigns.com/shop"):
            self.assertNotIn(private, log)
