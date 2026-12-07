from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.utils import timezone
from django.urls import reverse

from tradepilot.constants import Constants
from tradepilot_apps.common.models import AgentType, ProviderCode
from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.research.agents import legal_entity
from tradepilot_apps.research.agents.news_events import (
    MAX_AGE, NewsEventsHandler, build_news_prompt, parse_news, window_words,
)
from tradepilot_apps.research.agents.trade_fairs import TradeFairHandler, build_trade_fair_prompt
from tradepilot_apps.research.models import QUESTIONS, ResearchCriteria, ResearchRun
from tradepilot_apps.research.providers.base import GroundedAnswer
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.services.criteria_options import search_budget
from tradepilot_apps.research.services.handlers import HANDLERS, StepContext, planned_agents, register, source_allowed
from tradepilot_apps.research.tests.helpers import FakeReader, ScriptedHandler, make_page
from tradepilot_apps.research.tests.test_intelligence_steps import LAUNCH, TODAY, IntelligenceTestCase, news_answer
from tradepilot_apps.research.tests.test_run_api import RunApiTestCase

ALL_SOURCES = ["LLM_WEB_SEARCH", "WEBSITE_FETCH", "GLEIF", "APOLLO"]
ALL_QUESTIONS = list(QUESTIONS)
FACTS = PublicCompanyFacts("Park Life Designs", (), "parklifedesigns.com", "US")


def body(**changes) -> dict:
    return {"name": "Pet brands", "questions": ["WHAT_IT_SELLS"], "sources": ["LLM_WEB_SEARCH", "WEBSITE_FETCH"], **changes}


class PureRuleTests(SimpleTestCase):
    def test_the_twelve_questions_exist_and_each_needs_a_step(self) -> None:
        self.assertEqual(len(QUESTIONS), 12)
        self.assertTrue(all(steps for _, steps in QUESTIONS.values()))

    def test_depth_scales_the_servers_budget(self) -> None:
        self.assertEqual([search_budget(depth, 80) for depth in ("STANDARD", "COMPREHENSIVE", "DEEP_DIVE")], [40, 80, 120])
        self.assertEqual(search_budget("STANDARD", 1), 1)  # never zero: the database needs at least one call

    def test_planned_steps_follow_the_questions_and_always_start_with_identity(self) -> None:
        everything = {agent: ScriptedHandler(agent) for agent in AgentType}
        with mock.patch.dict(HANDLERS, everything, clear=True):
            self.assertEqual(planned_agents(["WHAT_IT_SELLS"], ["WEBSITE_FETCH"]), ["IDENTITY", "PRODUCT"])
            self.assertEqual(planned_agents(["EVENTS_TRIGGERS"], ["WEBSITE_FETCH"]), ["IDENTITY", "TRADE_FAIR", "NEWS_TRIGGER"])
            self.assertEqual(planned_agents(["PRODUCT_GAP", "PRICE_POSITIONING", "HOW_IT_SELLS"], ["WEBSITE_FETCH"]),
                             ["IDENTITY", "BUSINESS_MODEL", "COMPETITION", "TANSHU_FIT"])  # two questions on one step plan it once, in the usual order
            self.assertEqual(planned_agents(["WHAT_IT_SELLS"], ["WEBSITE_FETCH", "APOLLO"]), ["IDENTITY", "PRODUCT", "EVIDENCE"])
            self.assertEqual(len(planned_agents()), len(AgentType))  # no criteria: every registered step

    def test_a_step_with_no_handler_is_not_planned(self) -> None:
        with mock.patch.dict(HANDLERS, {AgentType.IDENTITY: ScriptedHandler(AgentType.IDENTITY)}, clear=True):
            self.assertEqual(planned_agents(["WHAT_IT_SELLS"], ["APOLLO"]), ["IDENTITY"])

    def test_a_source_is_allowed_unless_the_run_leaves_it_out(self) -> None:
        self.assertTrue(source_allowed(None, ProviderCode.GLEIF))
        self.assertTrue(source_allowed(SimpleNamespace(criteria_sources=None), ProviderCode.GLEIF))
        self.assertTrue(source_allowed(SimpleNamespace(criteria_sources=["GLEIF"]), ProviderCode.GLEIF))
        self.assertFalse(source_allowed(SimpleNamespace(criteria_sources=["APOLLO"]), ProviderCode.GLEIF))
        self.assertFalse(source_allowed(SimpleNamespace(criteria_sources=[]), ProviderCode.GLEIF))

    def test_the_window_words(self) -> None:
        self.assertEqual([window_words(days, "x") for days in (90, 365, 730)], ["90 days", "12 months", "24 months"])
        self.assertEqual(window_words(None, "three years"), "three years")


class RecencyParseTests(SimpleTestCase):
    def parse(self, line, max_age):
        return parse_news(news_answer((line, 0)), "Park Life Designs", TODAY, max_age=max_age)

    def test_a_day_older_than_the_window_is_dropped_but_the_line_stays(self) -> None:
        old = f"Launch: Park Life Designs launches a toy basket {TODAY - timedelta(days=200)}"
        [item] = self.parse(old, timedelta(days=90))
        self.assertIsNone(item.event_date)
        [item] = self.parse(old, MAX_AGE)
        self.assertEqual(item.event_date, TODAY - timedelta(days=200))

    def test_the_window_edge_is_inclusive(self) -> None:
        edge = f"Launch: Park Life Designs launches a toy basket {TODAY - timedelta(days=90)}"
        [item] = self.parse(edge, timedelta(days=90))
        self.assertEqual(item.event_date, TODAY - timedelta(days=90))

    def test_a_year_line_outside_the_window_is_not_an_event(self) -> None:
        line = "Trade fair: Park Life Designs at Pet Fair Asia, Shanghai, 2024"
        prefixes = {"trade fair": "TRADE_FAIR"}
        kept = parse_news(news_answer((line, 0)), "Park Life Designs", TODAY, prefixes=prefixes, require_year=True, max_age=MAX_AGE)
        dropped = parse_news(news_answer((line, 0)), "Park Life Designs", TODAY, prefixes=prefixes, require_year=True, max_age=timedelta(days=365))
        self.assertEqual((len(kept), len(dropped)), (1, 0))

    def test_the_prompts_name_the_window_and_keep_the_old_wording_by_default(self) -> None:
        self.assertIn("last 12 months", build_news_prompt(FACTS))
        self.assertIn("last 90 days", build_news_prompt(FACTS, "90 days"))
        self.assertIn("last three years", build_trade_fair_prompt(FACTS))
        self.assertIn("last 24 months", build_trade_fair_prompt(FACTS, "24 months"))


class CriteriaApiTests(RunApiTestCase):
    def create(self, **changes):
        return self.post("research-criteria-create", body(**changes))

    def make(self, **changes) -> int:
        response = self.create(**changes)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["data"]["criteriaId"]

    def test_every_route_needs_a_signed_in_user_and_its_own_verb(self) -> None:
        self.sign_out()
        for name, method in (("create", "post"), ("update", "put"), ("delete", "delete"), ("get", "get"), ("get-all", "get"), ("options-get", "get")):
            with self.subTest(route=name):
                self.assertEqual(getattr(self.client, method)(reverse(f"research-criteria-{name}")).status_code, 401)
        self.sign_in()
        for name, wrong in (("create", "get"), ("update", "post"), ("delete", "get"), ("get", "post"), ("get-all", "put"), ("options-get", "post")):
            with self.subTest(route=name, wrong=wrong):
                self.assertEqual(getattr(self.client, wrong)(reverse(f"research-criteria-{name}")).status_code, 405)

    def test_a_set_is_saved_with_defaults_and_read_back(self) -> None:
        data = self.create().json()["data"]
        self.assertEqual((data["name"], data["questions"], data["depth"], data["evidenceThreshold"], data["recency"], data["sources"]),
                         ("Pet brands", ["WHAT_IT_SELLS"], "COMPREHENSIVE", "ANY_SOURCE", "MONTHS_24", ["LLM_WEB_SEARCH", "WEBSITE_FETCH"]))
        self.assertEqual((data["createdById"], data["createdByName"]), (self.user.pk, self.user.name))
        self.assertEqual(set(data), {"criteriaId", "name", "questions", "depth", "evidenceThreshold", "recency", "sources", "createdById", "createdByName", "createdAt", "updatedAt"})
        got = self.get("research-criteria-get", criteria_id=data["criteriaId"]).json()["data"]
        self.assertEqual(got, data)

    def test_the_choices_are_checked(self) -> None:
        for payload in ({"questions": []}, {"questions": ["NOPE"]}, {"questions": ["WHAT_IT_SELLS", "WHAT_IT_SELLS"]}, {"sources": []},
                        {"sources": ["GLEIF"]}, {"sources": ["APOLLO", "GLEIF"]}, {"sources": ["LLM_WEB_SEARCH", "TRADE_DATA"]},
                        {"sources": ["GLEIF", "GLEIF", "WEBSITE_FETCH"]}, {"depth": "HUGE"}, {"recency": "FOREVER"}, {"evidence_threshold": "ALL"}, {"name": "   "}):
            with self.subTest(payload=payload):
                self.assertEqual(self.create(**payload).status_code, 400)
        self.assertEqual(ResearchCriteria.objects.count(), 0)

    def test_one_reading_source_is_enough(self) -> None:
        self.assertEqual(self.create(sources=["WEBSITE_FETCH"]).status_code, 201)
        self.assertEqual(self.create(name="Search only", sources=["LLM_WEB_SEARCH", "APOLLO"]).status_code, 201)

    def test_a_name_is_used_once_in_any_letter_case_until_the_set_is_deleted(self) -> None:
        first = self.make()
        clash = self.create(name="  PET BRANDS ")
        self.assertEqual(clash.status_code, 409)
        self.assertIn(Constants.criteria_name_taken, str(clash.json()))
        self.assertEqual(self.delete("research-criteria-delete", criteria_id=first).status_code, 200)
        self.assertEqual(self.create().status_code, 201)

    def test_an_update_changes_only_what_is_sent_and_is_checked_as_a_whole(self) -> None:
        criteria_id = self.make()
        data = self.put("research-criteria-update", {"criteria_id": criteria_id, "depth": "DEEP_DIVE", "questions": ["CHANNELS", "SOURCING"]}).json()["data"]
        self.assertEqual((data["depth"], data["questions"], data["name"], data["sources"]), ("DEEP_DIVE", ["CHANNELS", "SOURCING"], "Pet brands", ["LLM_WEB_SEARCH", "WEBSITE_FETCH"]))
        self.assertEqual(self.put("research-criteria-update", {"criteria_id": criteria_id}).status_code, 400)
        self.assertEqual(self.put("research-criteria-update", {"criteria_id": criteria_id, "sources": ["APOLLO"]}).status_code, 400)
        self.assertEqual(self.put("research-criteria-update", {"criteria_id": criteria_id, "questions": []}).status_code, 400)
        self.make(name="Other")
        clash = self.put("research-criteria-update", {"criteria_id": criteria_id, "name": "other"})
        self.assertEqual(clash.status_code, 409)
        self.assertIn(Constants.criteria_name_taken, str(clash.json()))
        self.assertEqual(self.put("research-criteria-update", {"criteria_id": criteria_id, "name": "PET BRANDS"}).status_code, 200)  # its own name is not a clash

    def test_everyone_reads_and_uses_a_set_but_only_its_creator_a_manager_or_an_admin_changes_it(self) -> None:
        criteria_id = self.make()
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.get("research-criteria-get", criteria_id=criteria_id).status_code, 200)
        self.assertEqual(self.get("research-criteria-get-all").json()["data"]["totalCount"], 1)
        self.assertEqual(self.put("research-criteria-update", {"criteria_id": criteria_id, "depth": "STANDARD"}).status_code, 403)
        self.assertEqual(self.delete("research-criteria-delete", criteria_id=criteria_id).status_code, 403)
        self.assertEqual(self.create(name="Theirs").status_code, 201)
        for email in ("manager@example.com", "admin@example.com"):
            self.sign_in_as(email)
            self.assertEqual(self.put("research-criteria-update", {"criteria_id": criteria_id, "depth": "STANDARD"}).status_code, 200, email)
        self.assertEqual(ResearchCriteria.objects.get(pk=criteria_id).depth, "STANDARD")

    def test_a_missing_or_deleted_set_is_a_404(self) -> None:
        criteria_id = self.make()
        self.delete("research-criteria-delete", criteria_id=criteria_id)
        self.assertEqual(self.get("research-criteria-get", criteria_id=criteria_id).status_code, 404)
        self.assertEqual(self.put("research-criteria-update", {"criteria_id": criteria_id, "depth": "STANDARD"}).status_code, 404)
        self.assertEqual(self.delete("research-criteria-delete", criteria_id=criteria_id).status_code, 404)
        self.assertEqual(self.get("research-criteria-get-all").json()["data"]["totalCount"], 0)

    def test_the_list_searches_the_name_filters_and_sorts(self) -> None:
        self.make(name="Alpha", depth="STANDARD")
        self.make(name="beta set", recency="DAYS_90")
        self.make(name="Gamma")
        names = lambda **q: [row["name"] for row in self.get("research-criteria-get-all", **q).json()["data"]["data"]]
        self.assertEqual(names(), ["Alpha", "beta set", "Gamma"])
        self.assertEqual(names(search_key="SET"), ["beta set"])
        self.assertEqual(names(depth="STANDARD"), ["Alpha"])
        self.assertEqual(names(recency="DAYS_90"), ["beta set"])
        self.assertEqual(names(created_by_id=self.user.pk), ["Alpha", "beta set", "Gamma"])
        self.assertEqual(names(created_by_id=self.admin.pk), [])
        self.assertEqual(names(sort_by="name", sort_order="desc"), ["Gamma", "beta set", "Alpha"])
        self.assertEqual(self.get("research-criteria-get-all", depth="HUGE").status_code, 400)
        self.assertEqual(self.get("research-criteria-get-all", depth="").status_code, 200)  # an empty filter box means not sent

    def test_the_options_list_what_a_form_offers(self) -> None:
        self.switch_on(max_source_queries_per_run=80)
        data = self.get("research-criteria-options-get").json()["data"]
        self.assertEqual([item["value"] for item in data["questions"]], ALL_QUESTIONS)
        self.assertTrue(all(item["label"] for item in data["questions"]))
        self.assertEqual({item["value"]: item["searchBudget"] for item in data["depths"]}, {"STANDARD": 40, "COMPREHENSIVE": 80, "DEEP_DIVE": 120})
        self.assertEqual([(item["value"], item["enforced"]) for item in data["evidenceThresholds"]],
                         [("ANY_SOURCE", False), ("PREFER_CORROBORATED", False), ("TWO_INDEPENDENT", False)])
        self.assertEqual({item["value"]: item["days"] for item in data["recencies"]}, {"DAYS_90": 90, "MONTHS_12": 365, "MONTHS_24": 730})
        self.assertEqual([item["sourceKey"] for item in data["sources"]], ALL_SOURCES)
        self.assertEqual(set(data["sources"][0]), {"sourceKey", "name", "state"})
        self.assertEqual(set(data), {"questions", "depths", "evidenceThresholds", "recencies", "sources"})

    def test_a_name_typed_by_a_person_is_not_logged(self) -> None:
        with self.assertLogs(level="INFO") as logged:
            self.create(name="mark-criteria-name-for-priya")
        self.assertNotIn("mark-criteria", "\n".join(logged.output))


class CriteriaRunTests(RunApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        for agent in (AgentType.PRODUCT, AgentType.BUSINESS_MODEL, AgentType.RETAIL_CHANNEL, AgentType.NEWS_TRIGGER, AgentType.TRADE_FAIR, AgentType.EVIDENCE):
            HANDLERS[agent] = ScriptedHandler(agent)
        self.switch_on(max_source_queries_per_run=80, max_grounded_calls_per_run=None)

    def finish_runs(self) -> None:
        """So the next request may start a run on the same company."""
        ResearchRun.objects.update(status="CANCELLED", finished_at=timezone.now())

    def criteria(self, **changes) -> ResearchCriteria:
        values = {"questions": ["WHAT_IT_SELLS"], "sources": ["LLM_WEB_SEARCH", "WEBSITE_FETCH"], **changes}
        return ResearchCriteria.create(changes.pop("name", "Set"), self.user.pk, **{k: v for k, v in values.items() if k != "name"})

    def start(self, criteria: ResearchCriteria | None = None, **payload) -> dict:
        extra = {"criteria_id": criteria.pk} if criteria else {}
        return self.run_of(self.start_run(**extra, **payload))

    def test_only_the_chosen_steps_are_planned_and_identity_always(self) -> None:
        data = self.start(self.criteria(questions=["EVENTS_TRIGGERS", "WHAT_IT_SELLS"]))
        self.assertEqual([step["agentType"] for step in data["steps"]], ["IDENTITY", "PRODUCT", "TRADE_FAIR", "NEWS_TRIGGER"])
        self.assertEqual([step["position"] for step in data["steps"]], [1, 2, 3, 4])

    def test_the_apollo_step_is_planned_only_when_that_source_is_ticked(self) -> None:
        self.assertNotIn("EVIDENCE", [s["agentType"] for s in self.start(self.criteria())["steps"]])
        self.finish_runs()
        self.assertIn("EVIDENCE", [s["agentType"] for s in self.start(self.criteria(name="With Apollo", sources=ALL_SOURCES))["steps"]])

    def test_the_run_keeps_its_own_copy_of_the_criteria_and_names_the_set(self) -> None:
        criteria = self.criteria(depth="STANDARD", recency="DAYS_90", evidence_threshold="TWO_INDEPENDENT")
        data = self.start(criteria)
        self.assertEqual((data["criteriaId"], data["criteriaName"], data["criteriaQuestions"], data["criteriaDepth"], data["criteriaEvidenceThreshold"],
                          data["criteriaRecencyDays"], data["criteriaSources"]),
                         (criteria.pk, "Set", ["WHAT_IT_SELLS"], "STANDARD", "TWO_INDEPENDENT", 90, ["LLM_WEB_SEARCH", "WEBSITE_FETCH"]))
        self.put("research-criteria-update", {"criteria_id": criteria.pk, "depth": "DEEP_DIVE", "questions": ["CHANNELS"], "sources": ["WEBSITE_FETCH"]})
        self.delete("research-criteria-delete", criteria_id=criteria.pk)
        again = self.get("research-run-get", run_id=data["runId"]).json()["data"]
        for key in ("criteriaQuestions", "criteriaDepth", "criteriaSources", "criteriaRecencyDays", "criteriaEvidenceThreshold", "criteriaId"):
            self.assertEqual(again[key], data[key], key)
        self.assertEqual([step["agentType"] for step in again["steps"]], ["IDENTITY", "PRODUCT"])

    def test_the_depth_sets_the_call_budget(self) -> None:
        budgets = {}
        for depth in ("STANDARD", "COMPREHENSIVE", "DEEP_DIVE"):
            data = self.start(self.criteria(name=depth, depth=depth))
            budgets[depth] = (data["maxSourceQueries"], data["maxGroundedQueries"])
            self.assertEqual(data["criteriaRecencyDays"], 730)  # the default window, 24 months
            self.finish_runs()
        self.assertEqual(budgets, {"STANDARD": (40, 40), "COMPREHENSIVE": (80, 80), "DEEP_DIVE": (120, 80)})

    def test_a_separate_paid_search_limit_still_applies_and_never_exceeds_the_total(self) -> None:
        self.switch_on(max_source_queries_per_run=80, max_grounded_calls_per_run=10)
        self.assertEqual(self.start(self.criteria(depth="STANDARD"))["maxGroundedQueries"], 10)
        self.finish_runs()
        self.switch_on(max_source_queries_per_run=4, max_grounded_calls_per_run=10)
        data = self.start(self.criteria(name="Small", depth="STANDARD"))
        self.assertEqual((data["maxSourceQueries"], data["maxGroundedQueries"]), (2, 2))

    def test_leaving_web_search_out_allows_no_paid_search(self) -> None:
        data = self.start(self.criteria(sources=["WEBSITE_FETCH"]))
        self.assertEqual((data["maxSourceQueries"], data["maxGroundedQueries"]), (80, 0))

    def test_a_run_without_criteria_is_what_it_was(self) -> None:
        data = self.start()
        self.assertEqual([step["agentType"] for step in data["steps"]], ["IDENTITY", "COMPANY", "BUSINESS_MODEL", "PRODUCT", "RETAIL_CHANNEL", "TRADE_FAIR", "NEWS_TRIGGER", "EVIDENCE"])
        self.assertEqual((data["maxSourceQueries"], data["maxGroundedQueries"]), (80, 80))
        for key in ("criteriaId", "criteriaName", "criteriaQuestions", "criteriaDepth", "criteriaEvidenceThreshold", "criteriaRecencyDays", "criteriaSources"):
            self.assertIsNone(data[key], key)

    def test_a_missing_or_deleted_set_is_a_404_and_starts_nothing(self) -> None:
        criteria = self.criteria()
        self.assertEqual(self.start_run(criteria_id=criteria.pk + 100).status_code, 404)
        self.delete("research-criteria-delete", criteria_id=criteria.pk)
        self.assertEqual(self.start_run(criteria_id=criteria.pk).status_code, 404)
        self.assertEqual(self.start_run(criteria_id=0).status_code, 400)
        self.assertEqual(ResearchRun.objects.count(), 0)

    def test_the_permission_to_ask_for_research_is_unchanged_by_a_set(self) -> None:
        criteria = self.criteria()
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.start_run(criteria_id=criteria.pk).status_code, 403)  # not the company's creator or owner
        self.assertEqual(ResearchRun.objects.count(), 0)

    def test_the_run_list_shows_the_set_used(self) -> None:
        criteria = self.criteria()
        self.start(criteria)
        row = self.get("research-run-get-all").json()["data"]["data"][0]
        self.assertEqual((row["criteriaId"], row["criteriaName"], row["criteriaDepth"]), (criteria.pk, "Set", "COMPREHENSIVE"))


class CriteriaStepTests(IntelligenceTestCase):
    """Steps that really run, with the fake provider and reader."""

    def setUp(self) -> None:
        super().setUp()
        register(TradeFairHandler())
        self.criteria = ResearchCriteria.create(
            "All", self.user.pk, questions=ALL_QUESTIONS, sources=ALL_SOURCES, recency="DAYS_90")

    def with_sources(self, *sources) -> ResearchCriteria:
        return ResearchCriteria.create("Some", self.user.pk, questions=ALL_QUESTIONS, sources=list(sources))

    def test_the_recency_window_goes_into_the_news_and_trade_fair_questions(self) -> None:
        run = self.go(identity_override_reason="Testing", criteria=self.criteria)
        self.assertEqual(run.criteria_recency_days, 90)
        news = [p for p in self.provider.prompts if "product launches" in p]
        fairs = [p for p in self.provider.prompts if "trade fairs" in p]
        self.assertTrue(news and fairs)
        self.assertTrue(all("last 90 days" in p for p in news + fairs), news + fairs)

    def test_the_window_is_in_the_second_wording_too(self) -> None:
        silent = GroundedAnswer(outcome=QueryOutcome.FOUND, text="", citations=(), supports=(), search_queries=(), model="fake-model")
        self.provider._respond = lambda prompt: silent  # an answer that did not search makes the step ask again in other words
        self.go(identity_override_reason="Testing", criteria=self.criteria)
        retries = [p for p in self.provider.prompts if p.startswith("Has Park Life") or p.startswith("What news has been published")]
        self.assertTrue(any("last 90 days" in p for p in retries if p.startswith("Has")), retries)

    def test_a_run_without_criteria_asks_with_the_old_windows(self) -> None:
        self.go(identity_override_reason="Testing")
        self.assertTrue(any("last 12 months" in p for p in self.provider.prompts if "product launches" in p))
        self.assertTrue(any("last three years" in p for p in self.provider.prompts if "trade fairs" in p))

    def test_web_search_left_out_means_no_search_at_all(self) -> None:
        run = self.go(identity_override_reason="Testing", criteria=self.with_sources("WEBSITE_FETCH"))
        self.assertEqual((self.provider.prompts, run.grounded_queries_used), ([], 0))
        self.assertTrue(self.provider.text_prompts)  # the website was still read and the plain model call still ran

    def test_the_website_left_out_means_no_page_is_read(self) -> None:
        run = self.go(identity_override_reason="Testing", criteria=self.with_sources("LLM_WEB_SEARCH", "GLEIF"))
        self.assertEqual(self.reader.requested, [])
        self.assertEqual(self.provider.text_prompts, [])  # nothing was read, so nothing was extracted
        self.assertTrue(self.provider.prompts)  # searches still ran

    def test_the_website_choice_applies_to_citation_links_too(self) -> None:
        context = StepContext(SimpleNamespace(run_id=1, company_id=1, criteria_sources=["LLM_WEB_SEARCH"]), None, None, None, None, reader=self.reader)
        self.assertIsNone(context.resolve_citation("https://vertexaisearch.cloud.google.com/grounding-api-redirect/x"))
        self.assertEqual(self.reader.resolved, [])
        result = context.read_page("https://parklifedesigns.com/")
        self.assertEqual((result.page, result.refusal.code), (None, "SOURCE_OFF"))
        self.assertEqual(self.reader.requested, [])
        self.assertEqual(context.pages, 0)

    def test_the_registry_left_out_means_no_lookup(self) -> None:
        with mock.patch.object(legal_entity.gleif, "build_gleif_client") as build, mock.patch.object(legal_entity, "_lookup", return_value=True) as looked:
            left_out = SimpleNamespace(run=SimpleNamespace(criteria_sources=["LLM_WEB_SEARCH"]))
            self.assertFalse(legal_entity.lookup_legal_entity(left_out, self.company))
            build.assert_not_called()
            looked.assert_not_called()
            ticked = SimpleNamespace(run=SimpleNamespace(criteria_sources=["GLEIF"]))
            self.assertTrue(legal_entity.lookup_legal_entity(ticked, self.company))
            looked.assert_called_once()

    def test_a_dated_event_older_than_the_window_loses_its_date_in_a_run(self) -> None:
        old = f"Launch: Park Life Designs launches a slow feeder bowl {date.today() - timedelta(days=200)}"
        self.news = news_answer((old, 0))
        self.go(identity_override_reason="Testing", criteria=self.criteria)
        from tradepilot_apps.events.models import BusinessEvent

        self.assertEqual([e.event_date for e in BusinessEvent.objects.filter(company=self.company, title__icontains="slow feeder")], [None])
