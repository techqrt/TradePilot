import logging
from datetime import date
from unittest import mock

from tradepilot_apps.common.models import AgentType, QueryOutcome, SourceType
from tradepilot_apps.dictionary.models import Cardinality, DataType
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.events.models import BusinessEvent, EventType
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion
from tradepilot_apps.research.agents.news_events import parse_news
from tradepilot_apps.research.agents.trade_fairs import F_TRADE_FAIRS, TradeFairHandler, build_trade_fair_prompt
from tradepilot_apps.research.models import GapReason, ProviderCallLog, ResearchGap, ResearchRun, RunStatus
from tradepilot_apps.research.providers.base import GroundedAnswer
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.services.handlers import register
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.tests.helpers import ResearchTestCase
from tradepilot_apps.research.tests.test_intelligence_steps import NEWS, OWN, PAGES, TODAY, news_answer
from tradepilot_apps.research.tests.test_market_steps import MarketTestCase

FAIR = "Trade fair: Park Life Designs exhibits at Atlanta Pet Expo, Atlanta, 2025"
FAIR2 = "Trade fair: Park Life Designs at SuperZoo Las Vegas 2024-08-13"


class TradeFairParseTests(MarketTestCase):
    def parse(self, *lines):
        return parse_news(news_answer(*lines), "Park Life Designs", TODAY, prefixes=TradeFairHandler.prefixes)

    def test_a_trade_fair_line_tied_to_a_page_is_an_event_and_a_valid_day_is_kept(self) -> None:
        first, second = self.parse((FAIR, 0), (FAIR2, 1))
        self.assertEqual((first.event_type, first.event_date, first.citation.url), (EventType.TRADE_FAIR, None, NEWS))
        self.assertEqual((second.event_date, second.title), (date(2024, 8, 13), "Park Life Designs at SuperZoo Las Vegas"))

    def test_news_kinds_are_not_trade_fairs_and_trade_fairs_are_not_news(self) -> None:
        self.assertEqual(self.parse(("Launch: Park Life Designs launches a bowl", 0)), [])
        self.assertEqual(parse_news(news_answer((FAIR, 0)), "Park Life Designs", TODAY), [])

    def test_a_fair_of_another_company_or_without_a_page_is_dropped(self) -> None:
        self.assertEqual(self.parse(("Trade fair: Some Other Brand exhibits at Atlanta Pet Expo 2025", 0)), [])
        unsupported = GroundedAnswer(outcome=QueryOutcome.FOUND, text=FAIR, citations=(), supports=(), model="m")
        self.assertEqual(parse_news(unsupported, "Park Life Designs", TODAY, prefixes=TradeFairHandler.prefixes), [])

    def test_the_prompt_forces_a_search_and_names_the_format(self) -> None:
        prompt = build_trade_fair_prompt(PublicCompanyFacts("Park Life Designs", (), "parklifedesigns.com", "US"))
        for expected in ("Park Life Designs (parklifedesigns.com)", "`Trade fair:`", "then the company's name", "only if you know the exact day"):
            self.assertIn(expected, prompt)
        self.assertTrue(prompt.startswith("Which trade fairs"))  # a question first: a command-style prompt made the model skip the search
        self.assertNotIn("Reply with ONE", prompt)


BOYCOTT = "Trade fair: Patagonia has famously maintained a long-standing boycott of major industry trade shows like Outdoor Retailer"
BOYCOTT_2024 = "Trade fair: Park Life Designs no longer attends the Outdoor Retailer show in 2024"


class TradeFairTruthTests(MarketTestCase):
    """Real run, 2026-11-24: the model wrote a statement that the company stays away inside the `Trade fair:` format, and it was stored."""

    def parse(self, *lines):
        return parse_news(news_answer(*lines), "Park Life Designs", TODAY, prefixes=TradeFairHandler.prefixes,
                          require_year=TradeFairHandler.require_year, refusals=TradeFairHandler.refusals)

    def test_a_line_with_no_year_is_not_a_fair(self) -> None:
        self.assertEqual(self.parse(("Trade fair: Park Life Designs has boycotted the big industry trade shows", 0)), [])
        self.assertEqual(self.parse(("Trade fair: Park Life Designs exhibits at Atlanta Pet Expo", 0)), [])

    def test_a_line_with_only_an_old_or_far_future_year_is_not_a_fair(self) -> None:
        self.assertEqual(self.parse(("Trade fair: Park Life Designs exhibited at Atlanta Pet Expo in 1999", 0)), [])
        self.assertEqual(self.parse(("Trade fair: Park Life Designs exhibited at Atlanta Pet Expo in 2019", 0)), [])
        self.assertEqual(self.parse(("Trade fair: Park Life Designs will exhibit at Atlanta Pet Expo in 2031", 0)), [])

    def test_a_year_from_three_years_ago_to_next_year_is_enough(self) -> None:
        for year in (2023, 2025, 2027):
            self.assertEqual(len(self.parse((f"Trade fair: Park Life Designs exhibits at Atlanta Pet Expo {year}", 0))), 1, year)

    def test_a_line_that_says_the_company_stays_away_is_not_a_fair_even_with_a_year(self) -> None:
        for line in (BOYCOTT_2024, "Trade fair: Park Life Designs withdrew from SuperZoo in 2025", "Trade fair: Park Life Designs has not exhibited at SuperZoo since 2024",
                     "Trade fair: Park Life Designs skipped Atlanta Pet Expo in 2025", "Trade fair: Park Life Designs is absent from SuperZoo 2025"):
            self.assertEqual(self.parse((line, 0)), [], line)

    def test_each_refusal_word_alone_is_enough(self) -> None:
        for word in ("boycotts", "withdrew from", "stopped exhibiting at", "declined", "ceased attending", "refuses to attend", "pulled out of", "instead of"):
            self.assertEqual(self.parse((f"Trade fair: Park Life Designs {word} SuperZoo in 2025", 0)), [], word)

    def test_the_real_boycott_line_gives_nothing(self) -> None:
        self.assertEqual(parse_news(news_answer((BOYCOTT.replace("Patagonia", "Park Life Designs"), 0)), "Park Life Designs", TODAY,
                                    prefixes=TradeFairHandler.prefixes, require_year=True, refusals=TradeFairHandler.refusals), [])

    def test_news_lines_are_not_held_to_the_year_rule(self) -> None:
        self.assertEqual(len(parse_news(news_answer(("Launch: Park Life Designs launches a slow feeder bowl", 0)), "Park Life Designs", TODAY)), 1)


class TradeFairStepTests(MarketTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.defs[F_TRADE_FAIRS] = make_definition(F_TRADE_FAIRS, data_type=DataType.LIST, cardinality=Cardinality.MANY)

    def setUp(self) -> None:
        super().setUp()
        register(TradeFairHandler())
        self.fairs = news_answer((FAIR, 0), (FAIR2, 1))
        retail = self.provider._respond
        self.provider._respond = lambda prompt: self.fairs if "trade fairs or trade shows" in prompt else retail(prompt)

    def test_fairs_are_stored_as_unverified_events_with_their_claim_page_and_quote(self) -> None:
        self.full_run()
        events = BusinessEvent.objects.filter(company=self.company, event_type=EventType.TRADE_FAIR).order_by("pk")
        self.assertEqual(events.count(), 2)
        first = events[0]
        self.assertEqual((first.verification_status, first.is_buying_trigger, first.event_date), ("UNVERIFIED", False, None))
        claim = first.evidence_claims.get()
        self.assertEqual((claim.field_definition.field_key, claim.source.url, claim.source_type, claim.supporting_evidence, claim.is_ai_generated),
                         (F_TRADE_FAIRS, NEWS, SourceType.NEWS_PRESS, FAIR, True))
        self.assertEqual(events[1].event_date, date(2024, 8, 13))

    def test_a_boycott_statement_in_the_fair_format_leaves_a_gap_and_no_event(self) -> None:
        self.fairs = news_answer((BOYCOTT.replace("Patagonia", "Park Life Designs"), 0), (BOYCOTT_2024, 1))
        self.full_run()
        self.assertEqual(BusinessEvent.objects.filter(event_type=EventType.TRADE_FAIR).count(), 0)
        self.assertEqual(self.claims(F_TRADE_FAIRS), [])
        self.assertEqual(self.gaps(F_TRADE_FAIRS).get().reason, GapReason.UNKNOWN)

    def test_a_page_of_the_companys_own_site_is_an_official_source(self) -> None:
        self.fairs = news_answer((FAIR, 2))
        self.full_run()
        self.assertEqual(self.claims(F_TRADE_FAIRS)[0].source_type, SourceType.OFFICIAL_COMPANY)

    def test_running_again_does_not_duplicate_fairs(self) -> None:
        self.full_run()
        self.full_run()
        self.assertEqual(BusinessEvent.objects.filter(event_type=EventType.TRADE_FAIR).count(), 2)

    def test_it_costs_one_grounded_search_labelled_for_the_report(self) -> None:
        self.full_run()
        rows = ProviderCallLog.objects.filter(prompt_label="tradefair.find_events")
        self.assertEqual((rows.count(), rows.get().kind), (1, "SEARCH"))

    def test_nothing_found_leaves_a_gap_with_the_reason_and_no_trigger_gaps(self) -> None:
        self.fairs = news_answer(("Hiring: Park Life Designs hires a buyer", 0))
        self.full_run()
        self.assertEqual(BusinessEvent.objects.filter(event_type=EventType.TRADE_FAIR).count(), 0)
        self.assertEqual(self.gaps(F_TRADE_FAIRS).get().reason, GapReason.UNKNOWN)
        self.assertEqual(self.gaps(F_TRADE_FAIRS).get().description, "The search found no dated or described event with a page of its own.")
        # Exactly one gap from this step (no gap on the news fields) and none left for a person's buying-trigger judgement.
        ours = ResearchGap.objects.filter(company=self.company, description="The search found no dated or described event with a page of its own.")
        self.assertEqual([gap.field_definition_id for gap in ours], [self.defs[F_TRADE_FAIRS].pk])
        self.assertFalse(ResearchGap.objects.filter(description__contains="buying trigger").exists())

    def test_a_search_that_answered_without_a_page_says_so(self) -> None:
        self.fairs = GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model")
        self.full_run()
        self.assertEqual(self.gaps(F_TRADE_FAIRS).get().description, "The search returned no cited page.")

    def test_without_the_dictionary_row_no_fair_is_stored(self) -> None:
        from tradepilot_apps.dictionary.models import FieldDefinition

        FieldDefinition.objects.filter(field_key=F_TRADE_FAIRS).delete()
        self.full_run()
        self.assertEqual(BusinessEvent.objects.filter(event_type=EventType.TRADE_FAIR).count(), 0)

    def test_no_headline_reaches_the_log(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logs:
            self.full_run()
        self.assertNotIn("Atlanta Pet Expo", "\n".join(logs.output))

    def test_the_app_registers_the_step_between_people_and_news(self) -> None:
        from tradepilot_apps.research.apps import ResearchConfig  # noqa: F401
        from tradepilot_apps.research.services.handlers import AGENT_ORDER

        self.assertLess(AGENT_ORDER.index(AgentType.PEOPLE), AGENT_ORDER.index(AgentType.TRADE_FAIR))
        self.assertLess(AGENT_ORDER.index(AgentType.TRADE_FAIR), AGENT_ORDER.index(AgentType.NEWS_TRIGGER))


class SuggestionsAfterARunTests(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        ResearchGap.objects.create(company=self.company, description="Marketplaces need checking", reason=GapReason.NEEDS_VERIFICATION)

    def start_and_run(self, *agents, **options):
        for agent in agents or (AgentType.IDENTITY, AgentType.COMPANY):
            self.register(agent, **options)
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        self.deliver_all()
        run.refresh_from_db()
        return run

    def test_a_finished_run_proposes_suggestions_from_the_open_gaps(self) -> None:
        run = self.start_and_run()
        self.assertEqual(run.status, RunStatus.STOPPED_THRESHOLDS_MET)
        [suggestion] = ActionSuggestion.objects.all()
        self.assertEqual((suggestion.suggestion_type, suggestion.verification_status, suggestion.state, suggestion.generated_by),
                         ("RESEARCH_GAP", "INFERRED", "SUGGESTED", "rules:research-v1"))
        self.assertFalse(Action.objects.exists())

    def test_nothing_is_proposed_while_the_run_is_still_going(self) -> None:
        for agent in (AgentType.IDENTITY, AgentType.COMPANY):
            self.register(agent)
        ResearchRuns.start(self.company.pk, self.user.pk)
        self.assertEqual(ActionSuggestion.objects.count(), 0)

    def test_a_run_stopped_for_no_progress_or_budget_or_failure_also_proposes(self) -> None:
        run = self.start_and_run(AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, asks=1, added_evidence=False)
        self.assertEqual(run.status, RunStatus.STOPPED_NO_PROGRESS)
        self.assertEqual(ActionSuggestion.objects.count(), 1)

    def test_a_failed_run_proposes_too(self) -> None:
        run = self.start_and_run()
        ActionSuggestion.objects.all().delete()
        other = ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.user)
        ResearchRuns.finish(other.pk, RunStatus.FAILED, "step 1 (IDENTITY) failed: X")
        self.assertEqual(ActionSuggestion.objects.count(), 1)
        self.assertEqual(run.status, RunStatus.STOPPED_THRESHOLDS_MET)

    def test_a_cancelled_run_proposes_nothing(self) -> None:
        for agent in (AgentType.IDENTITY, AgentType.COMPANY):
            self.register(agent)
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        self.assertTrue(ResearchRuns.cancel(run.pk))
        self.assertEqual(ActionSuggestion.objects.count(), 0)

    def test_a_second_run_does_not_duplicate_suggestions(self) -> None:
        self.start_and_run()
        self.start_and_run()
        self.assertEqual(ActionSuggestion.objects.count(), 1)

    def test_a_failure_in_the_source_never_changes_how_the_run_ended(self) -> None:
        with mock.patch("tradepilot_apps.research.services.suggestion_source.ResearchSuggestionSource.suggest", side_effect=RuntimeError("boom Zzyzx")):
            with self.assertLogs(level=logging.ERROR) as logs:
                run = self.start_and_run()
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_THRESHOLDS_MET, "all planned steps finished"))
        self.assertEqual(ActionSuggestion.objects.count(), 0)
        self.assertIn("Could not propose suggestions", "\n".join(logs.output))

    def test_the_hook_only_ever_ends_a_run_once(self) -> None:
        run = self.start_and_run()
        self.assertFalse(ResearchRuns.finish(run.pk, RunStatus.FAILED, "again"))
        self.assertEqual(ActionSuggestion.objects.count(), 1)

    def test_the_identity_gate_still_applies_to_a_pitch_made_after_a_run(self) -> None:
        from tradepilot_apps.scoring.models import OpportunityKind, ProductOpportunity

        ProductOpportunity.objects.create(company=self.company, opportunity_kind=OpportunityKind.TOP_OPPORTUNITY, rank=1, title="Jacket",
                                          rationale="r", generated_by="research:tanshu_fit")
        self.start_and_run()
        pitch = ActionSuggestion.objects.get(dedupe_key__startswith="rules:opportunity")
        self.assertEqual((pitch.suggestion_type, pitch.title), ("RESEARCH_GAP", "Resolve identity first: Prepare a pitch: Jacket"))


class SubjectTests(MarketTestCase):
    def test_the_company_is_named_with_its_site_and_other_names_and_nothing_else(self) -> None:
        self.assertEqual(PublicCompanyFacts("Park Life Designs", ("Park Life",), "parklifedesigns.com", "US").as_subject(),
                         "Park Life Designs (parklifedesigns.com, also known as Park Life)")
        self.assertEqual(PublicCompanyFacts("Park Life Designs", (), None, "US").as_subject(), "Park Life Designs")
