import logging
from datetime import date, timedelta
from unittest import mock

from django.test import SimpleTestCase
from django.utils import timezone

from tradepilot_apps.common.models import AgentType, QueryOutcome, SourceType
from tradepilot_apps.companies.models import CompanyRelationship
from tradepilot_apps.dictionary.models import Cardinality, DataType
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.events.models import BusinessEvent, EventType
from tradepilot_apps.research.agents.competition import CompetitionHandler, build_competition_prompt, parse_competitors
from tradepilot_apps.research.agents.news_events import NewsEventsHandler, build_news_prompt, parse_news
from tradepilot_apps.research.agents.tanshu_fit import TanshuFitHandler, words_of
from tradepilot_apps.research.models import GapReason, ProviderCallLog
from tradepilot_apps.research.providers.base import GroundedAnswer
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.services.handlers import register
from tradepilot_apps.research.tests.test_market_steps import MarketTestCase, answer
from tradepilot_apps.scoring.models import OpportunityKind, ProductOpportunity
from tradepilot_apps.tanshu.models import TanshuCapability

NEWS = "https://redirect.example/news"
BLOG = "https://redirect.example/blog"
OWN = "https://redirect.example/own"
PAGES = (("newsdaily.example", NEWS), ("blog.example", BLOG), ("parklifedesigns.com", OWN))
LAUNCH = "Launch: Park Life Designs launches a slow feeder bowl 2026-10-05"
EXPAND = "Expansion: Park Life Designs opens a warehouse in Ohio"
STORES = "New stores: Park Life Designs enters 40 Target stores"
TODAY = date(2026, 11, 24)


def news_answer(*lines, pages=PAGES):
    return answer(*lines, pages=pages)


class NewsParseTests(SimpleTestCase):
    def parse(self, *lines):
        return parse_news(news_answer(*lines), "Park Life Designs", TODAY)

    def test_each_kind_maps_to_an_event_type_and_a_valid_recent_day_is_kept(self) -> None:
        items = self.parse((LAUNCH, 0), (EXPAND, 1), (STORES, 0))
        self.assertEqual([(i.event_type, i.event_date) for i in items],
                         [(EventType.PRODUCT_LAUNCH, date(2026, 10, 5)), (EventType.EXPANSION, None), (EventType.NEW_STORES, None)])
        self.assertEqual(items[0].title, "Park Life Designs launches a slow feeder bowl")  # the day is taken out of the title
        self.assertEqual(items[0].citation.url, NEWS)

    def test_a_day_in_the_future_or_over_three_years_old_or_impossible_is_dropped_not_guessed(self) -> None:
        for day in ("2026-11-25", "2023-11-23", "2026-02-30"):
            [item] = self.parse((f"Launch: Park Life Designs launches a toy basket {day}", 0))
            self.assertIsNone(item.event_date, day)
            self.assertNotIn(day, item.title)
        [item] = self.parse(("Launch: Park Life Designs launches a toy basket 2026-11-24", 0))
        self.assertEqual(item.event_date, TODAY)
        [item] = self.parse(("Launch: Park Life Designs launches a toy basket 2023-12-01", 0))
        self.assertEqual(item.event_date, date(2023, 12, 1))

    def test_a_line_without_support_page_known_kind_or_the_company_name_is_not_an_event(self) -> None:
        for line in ("Hiring: Park Life Designs hires a buyer", "Launch: A competitor launches a bowl", "Launch Park Life Designs launches a bowl",
                     "Launch: Park Life Designs", "just text"):
            self.assertEqual(self.parse((line, 0)), [], line)
        unsupported = GroundedAnswer(outcome=QueryOutcome.FOUND, text=LAUNCH, citations=(), supports=(), model="m")
        self.assertEqual(parse_news(unsupported, "Park Life Designs", TODAY), [])

    def test_the_company_name_check_uses_the_first_two_words_ignoring_spacing_and_case(self) -> None:
        self.assertEqual(len(self.parse(("Launch: PARKLIFE launches new bowls", 0))), 1)
        self.assertEqual(self.parse(("Launch: Park Avenue launches new bowls", 0)), [])

    def test_repeats_are_folded_and_the_list_is_capped(self) -> None:
        self.assertEqual(len(self.parse((LAUNCH, 0), (LAUNCH.lower().replace("launch:", "Launch:"), 1))), 1)
        many = [(f"Launch: Park Life Designs launches product number{'x' * n}", 0) for n in range(1, 15)]
        self.assertEqual(len(self.parse(*many)), 8)

    def test_the_prompt_asks_for_company_named_headlines_and_exact_days_only(self) -> None:
        prompt = build_news_prompt(PublicCompanyFacts("Park Life Designs", (), "parklifedesigns.com", "US"))
        for expected in ("Park Life Designs (parklifedesigns.com)", "last 12 months", "contains the company's name", "only if you know the exact day", "`Launch:`"):
            self.assertIn(expected, prompt)
        self.assertTrue(prompt.startswith("What product launches"))  # a question first: a command-style prompt made the model skip the search
        self.assertNotIn("Reply with ONE", prompt)


class CompetitionParseTests(SimpleTestCase):
    def parse(self, *lines, own="parklifedesigns.com"):
        return parse_competitors(news_answer(*lines), "Park Life Designs", own)

    def test_brands_tied_to_a_page_are_kept_without_bullets_or_numbers(self) -> None:
        found = self.parse(("- Bowl Brand", 0), ("2. Mutt Gear", 1), ("* Paw Co", 0))
        self.assertEqual([c.name for c in found], ["Bowl Brand", "Mutt Gear", "Paw Co"])

    def test_the_company_itself_the_own_site_urls_and_repeats_are_dropped(self) -> None:
        found = self.parse(("Park Life Designs", 0), ("Park Life", 0), ("Own Page Brand", 2), ("Bowl Brand", 0), ("see http://x.example", 0), ("Note: something", 0),
                           ("bowl  brand", 1), ("A", 0))
        self.assertEqual([c.name for c in found], ["Bowl Brand"])  # a brand tied only to the own site (page 2) is skipped; repeats fold

    def test_a_line_with_no_cited_page_is_not_evidence(self) -> None:
        self.assertEqual(parse_competitors(GroundedAnswer(outcome=QueryOutcome.FOUND, text="Bowl Brand", supports=(), citations=(), model="m"),
                                           "Park Life Designs", ""), [])

    def test_the_list_is_capped(self) -> None:
        self.assertEqual(len(self.parse(*[(f"Brand{'x' * n}", 0) for n in range(1, 15)])), 8)

    def test_the_prompt_says_to_exclude_the_company(self) -> None:
        prompt = build_competition_prompt(PublicCompanyFacts("Park Life Designs", (), "parklifedesigns.com", "US"))
        self.assertIn("Do not list Park Life Designs itself", prompt)
        self.assertTrue(prompt.startswith("Who are the main competitor brands of Park Life Designs (parklifedesigns.com)"))
        self.assertNotIn("Reply with ONE", prompt)


class WordTests(SimpleTestCase):
    def test_words_are_four_letters_plus_singular_and_without_filler(self) -> None:
        self.assertEqual(words_of("Pet Bowls and Products, Toy Baskets"), {"bowl", "basket"})
        self.assertEqual(words_of("Cat 3D Mats"), {"mats"})  # a short word keeps its s (only words over four letters lose one)
        self.assertEqual(words_of("Women's Kids' Gift Guide Men's"), set())  # audience and menu labels are not categories
        self.assertEqual(words_of(""), set())
        self.assertEqual(words_of(None), set())


class IntelligenceTestCase(MarketTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        many = {"data_type": DataType.LIST, "cardinality": Cardinality.MANY}
        for key in ("events.recent_product_launches", "events.recent_expansion", "competition.main_competitor_brands"):
            cls.defs[key] = make_definition(key, **many)
        for key in ("events.buying_trigger", "events.evidence_of_buying_trigger", "competition.competitive_situation"):
            cls.defs[key] = make_definition(key)

    def setUp(self) -> None:
        super().setUp()
        for handler in (NewsEventsHandler(), CompetitionHandler(), TanshuFitHandler()):
            register(handler)
        self.news = news_answer((LAUNCH, 0), (EXPAND, 1), (STORES, 0))
        self.rivals = news_answer(("Bowl Brand", 0), ("Mutt Gear", 1))
        retail = self.provider._respond
        self.provider._respond = lambda prompt: (self.news if "product launches" in prompt else
                                                 self.rivals if "competitor" in prompt else retail(prompt))

    def capability(self, category="Pet bowls", name="Ceramic pet bowl", **extra):
        return TanshuCapability.objects.create(category=category, product_name=name, created_by=self.user, **extra)


class NewsStepTests(IntelligenceTestCase):
    def test_events_are_stored_with_their_claim_page_and_quote(self) -> None:
        self.full_run()
        events = {e.event_type: e for e in BusinessEvent.objects.filter(company=self.company)}
        self.assertEqual(set(events), {EventType.PRODUCT_LAUNCH, EventType.EXPANSION, EventType.NEW_STORES})
        launch = events[EventType.PRODUCT_LAUNCH]
        self.assertEqual((launch.event_date, launch.verification_status, launch.is_buying_trigger), (date(2026, 10, 5), "UNVERIFIED", False))
        claim = launch.evidence_claims.get()
        self.assertEqual((claim.source.url, claim.source_type, claim.supporting_evidence, claim.is_ai_generated),
                         (NEWS, SourceType.NEWS_PRESS, LAUNCH, True))
        self.assertEqual(claim.field_definition.field_key, "events.recent_product_launches")
        self.assertEqual({c.field_definition.field_key for c in events[EventType.NEW_STORES].evidence_claims.all()}, {"events.recent_expansion"})

    def test_a_recent_event_fills_the_buying_trigger_as_inferred_with_its_page(self) -> None:
        self.news = news_answer((EXPAND, 1))
        self.full_run()
        self.assertFalse(BusinessEvent.objects.filter(is_buying_trigger=True).exists())
        [claim] = self.claims("events.buying_trigger")
        self.assertEqual((claim.value, claim.verification_status, claim.source.url, claim.is_ai_generated),
                         ("Recent expansion: Park Life Designs opens a warehouse in Ohio", "INFERRED", BLOG, False))
        self.assertEqual(self.gaps("events.evidence_of_buying_trigger").get().reason, GapReason.NEEDS_VERIFICATION)
        self.assertEqual(self.claims("events.evidence_of_buying_trigger"), [])

    def test_running_again_keeps_one_trigger(self) -> None:
        self.news = news_answer((EXPAND, 1))
        self.full_run()
        self.full_run()
        self.assertEqual(len(self.claims("events.buying_trigger")), 1)

    def test_with_no_recent_event_the_trigger_stays_a_gap(self) -> None:
        self.news = news_answer(("Launch: Park Life Designs launches an old bowl 2024-01-05", 0))
        self.full_run()
        self.assertEqual(self.claims("events.buying_trigger"), [])
        self.assertEqual(self.gaps("events.buying_trigger").get().reason, GapReason.NEEDS_VERIFICATION)

    def test_a_page_of_the_companys_own_site_is_an_official_source(self) -> None:
        self.news = news_answer((LAUNCH, 2))
        self.full_run()
        self.assertEqual(self.claims("events.recent_product_launches")[0].source_type, SourceType.OFFICIAL_COMPANY)

    def test_running_again_does_not_duplicate_events(self) -> None:
        self.full_run()
        self.full_run()
        self.assertEqual(BusinessEvent.objects.filter(company=self.company).count(), 3)

    def test_an_event_needs_its_claim_so_with_no_dictionary_row_none_is_stored(self) -> None:
        from tradepilot_apps.dictionary.models import FieldDefinition

        FieldDefinition.objects.filter(field_key__in=("events.recent_product_launches", "events.recent_expansion")).delete()
        self.full_run()
        self.assertEqual(BusinessEvent.objects.count(), 0)

    def test_nothing_found_leaves_gaps_with_the_reason(self) -> None:
        self.news = news_answer(("Hiring: Park Life Designs hires a buyer", 0))
        self.full_run()
        self.assertEqual(BusinessEvent.objects.count(), 0)
        self.assertEqual(self.gaps("events.recent_product_launches").get().description, "The search found no dated or described event with a page of its own.")

    def test_a_search_that_answered_without_a_page_leaves_that_reason(self) -> None:
        self.news = GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model")
        self.full_run()
        self.assertEqual(self.gaps("events.recent_expansion").get().description, "The search returned no cited page.")

    def test_the_grounded_budget_is_respected_with_a_clear_gap(self) -> None:
        self.configure(max_grounded_calls_per_run=1)
        self.full_run()
        self.assertEqual(BusinessEvent.objects.count(), 0)  # the retail step used the only search
        self.assertEqual(self.gaps("events.recent_product_launches").get().description, "No grounded search was left in this run.")

    def test_the_search_is_labelled_for_the_cost_report_and_no_headline_reaches_the_log(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logged:
            self.full_run()
        self.assertIn("news.find_events", ProviderCallLog.objects.values_list("prompt_label", flat=True))
        self.assertNotIn("slow feeder", "\n".join(logged.output))


class CompetitionStepTests(IntelligenceTestCase):
    def test_each_brand_is_a_claim_with_its_page_and_no_relationship_is_created(self) -> None:
        self.full_run()
        claims = self.claims("competition.main_competitor_brands")
        self.assertEqual(sorted(c.value[0] for c in claims), ["Bowl Brand", "Mutt Gear"])
        self.assertEqual({(c.source_type, c.verification_status) for c in claims}, {(SourceType.NEWS_PRESS, "UNVERIFIED")})
        self.assertEqual(CompanyRelationship.objects.count(), 0)

    def test_the_competitive_situation_is_left_to_a_person(self) -> None:
        self.full_run()
        self.assertEqual(self.claims("competition.competitive_situation"), [])
        self.assertEqual(self.gaps("competition.competitive_situation").get().reason, GapReason.NEEDS_VERIFICATION)

    def test_nothing_found_opens_a_gap(self) -> None:
        self.rivals = news_answer(("A", 0))
        self.full_run()
        self.assertEqual(self.gaps("competition.main_competitor_brands").get().reason, GapReason.UNKNOWN)


class TanshuFitTests(IntelligenceTestCase):
    def opportunities(self, kind=None):
        rows = ProductOpportunity.objects.filter(company=self.company)
        return list(rows.filter(opportunity_kind=kind) if kind else rows)

    def test_with_no_capabilities_nothing_is_invented(self) -> None:
        self.full_run()
        self.assertEqual(self.opportunities(), [])

    def test_a_capability_sharing_words_with_a_product_category_becomes_a_ranked_recommendation(self) -> None:
        bowl = self.capability()
        self.capability("Textiles", "Cotton tote bag")
        self.full_run()
        [top] = self.opportunities(OpportunityKind.TOP_OPPORTUNITY)
        self.assertEqual((top.capability_id, top.rank, top.verification_status, top.generated_by), (bowl.pk, 1, "INFERRED", "research:tanshu_fit"))
        self.assertIn("bowl", top.rationale)
        self.assertIn("not a sign that the company wants it", top.rationale)
        cited = {c.field_definition.field_key for c in top.evidence_claims.all()}
        self.assertTrue(cited <= {"product.primary_product_category", "product.product_categories"} and cited)

    def test_categories_no_capability_matches_become_white_space_rows_with_a_gap_text(self) -> None:
        self.capability()  # matches bowls only; placemats and toy baskets are uncovered
        self.full_run()
        white = self.opportunities(OpportunityKind.WHITE_SPACE)
        titles = sorted(w.title for w in white)
        self.assertEqual(titles, ['No Tanshu capability for "Placemats"', 'No Tanshu capability for "Toy Baskets"'])
        for row in white:
            self.assertIsNone(row.capability_id)
            self.assertIsNone(row.rank)
            self.assertIn("does not describe it yet", row.gap_description)
            self.assertEqual(row.evidence_claims.count(), 1)

    def test_at_most_three_top_and_three_white_space_rows_best_first(self) -> None:
        for name in ("Ceramic pet bowl", "Steel pet bowl", "Glass pet bowl", "Wooden pet bowl"):
            self.capability("Pet bowls", name)
        self.capability("Pet bowls", "Ceramic bowl placemat toy basket", description="bowl placemat basket")
        self.full_run()
        top = self.opportunities(OpportunityKind.TOP_OPPORTUNITY)
        self.assertEqual([t.rank for t in top], [1, 2, 3])
        self.assertIn("placemat", top[0].title.casefold())  # shares the most words, so it ranks first

    def test_a_menu_label_with_no_meaningful_word_is_not_white_space(self) -> None:
        import json

        from tradepilot_apps.research.tests.test_identity import HOME
        from tradepilot_apps.research.tests.test_profile_steps import site_home

        menu = "Women's Men's Kids' Gift Guide Placemats"
        self.reader.pages[HOME] = site_home(text=f"{site_home().text} {menu}")
        self.replies["product"] = json.dumps({
            "product.product_categories": {"value": ["Women's", "Men's", "Kids'", "Gift Guide", "Placemats"], "page": 1, "quote": menu},
        })
        self.capability("Textiles", "Cotton tote bag")
        self.full_run()
        self.assertEqual([w.title for w in self.opportunities(OpportunityKind.WHITE_SPACE)], ['No Tanshu capability for "Placemats"'])

    def test_white_space_is_capped_at_three(self) -> None:
        import json

        self.replies["product"] = json.dumps({
            "product.primary_product_category": {"value": "pet bowls", "page": 1, "quote": "We design our own brand of pet bowls"},
            "product.product_categories": {"value": ["Placemats", "Toy Baskets", "Treat Jars", "Cats Only"], "page": 1,
                                           "quote": "Cats Only Pet Bowls Placemats Toy Baskets Treat Jars"},
        })
        self.capability("Textiles", "Cotton tote bag")
        self.full_run()
        self.assertEqual(len(self.opportunities(OpportunityKind.WHITE_SPACE)), 3)
        self.assertEqual(self.opportunities(OpportunityKind.TOP_OPPORTUNITY), [])

    def test_a_deactivated_capability_is_ignored(self) -> None:
        bowl = self.capability()
        TanshuCapability.objects.filter(pk=bowl.pk).update(is_active=False)
        self.full_run()
        self.assertEqual(self.opportunities(), [])

    def test_a_retried_step_does_not_store_the_recommendations_twice(self) -> None:
        self.capability()
        run = self.go(identity_override_reason="Testing")
        before = len(self.opportunities())
        from tradepilot_apps.research.services.handlers import StepContext

        context = mock.Mock(spec=StepContext, company_id=self.company.pk, run=run)
        TanshuFitHandler().run(context)
        self.assertEqual(len(self.opportunities()), before)

    def test_claims_from_a_restricted_source_are_not_used(self) -> None:
        from tradepilot_apps.common.models import ComplianceStatus
        from tradepilot_apps.evidence.models import Source

        self.capability()
        self.full_run()
        ProductOpportunity.objects.all().delete()
        Source.objects.update(compliance_status=ComplianceStatus.RESTRICTED)
        run = self.go(identity_override_reason="Testing")
        self.assertEqual(self.opportunities(), [])
        self.assertTrue(run.pk)

    def test_no_score_is_created(self) -> None:
        from tradepilot_apps.scoring.models import OpportunityScore

        self.capability()
        self.full_run()
        self.assertEqual(OpportunityScore.objects.count(), 0)
