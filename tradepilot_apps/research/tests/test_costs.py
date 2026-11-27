import io
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase

from tradepilot.config import Configurations, configurations
from tradepilot_apps.common.models import AgentType, QueryOutcome
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import DataType
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.agents.identity import IdentityHandler
from tradepilot_apps.research.models import CallKind, ProviderCallLog, ProviderConfig, ResearchRun, ResearchStep
from tradepilot_apps.research.providers import pricing
from tradepilot_apps.research.providers.base import GroundedAnswer, TextAnswer
from tradepilot_apps.research.providers.fake import FakeProvider, found, text
from tradepilot_apps.research.providers.gateway import PROVIDER_CODE, ResearchGateway
from tradepilot_apps.research.providers.gemini import GeminiProvider
from tradepilot_apps.research.providers.pricing import cost_micros, dollars
from tradepilot_apps.research.services import costs as costs_module
from tradepilot_apps.research.services.costs import month_to_date_searches, run_cost
from tradepilot_apps.research.services.handlers import HANDLERS
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.tests.helpers import FakeReader, ResearchTestCase
from tradepilot_apps.research.tests.test_identity import ABOUT, HOME, home_page, make_page, reply
from tradepilot_apps.research.tests.test_providers import ClientStub, candidate, response

BASE = {"SECRET_KEY": "k" * 40}
MODEL = "gemini-3.5-flash-lite"


def with_prices(**changes):
    return mock.patch.object(pricing, "configurations", replace(configurations, **changes))


class PricingTests(SimpleTestCase):
    def test_a_known_model_is_priced_from_its_tokens(self) -> None:
        # 1196 x 0.30 + 84 x 2.50 = 358.8 + 210 = 568.8 micro-dollars, rounded to 569
        self.assertEqual(cost_micros(MODEL, 1196, 84), (569, True))
        self.assertEqual(cost_micros("gemini-3.1-flash-lite", 1_000_000, 1_000_000), (1_750_000, True))

    def test_each_grounded_search_costs_fourteen_thousandths_of_a_dollar(self) -> None:
        self.assertEqual(cost_micros(MODEL, 0, 0, searches=1), (14_000, True))
        self.assertEqual(cost_micros(MODEL, 1000, 0, searches=4), (300 + 56_000, True))

    def test_a_model_with_no_known_price_costs_zero_and_says_so(self) -> None:
        self.assertEqual(cost_micros("some-other-model", 5000, 500, searches=2), (0, False))

    def test_prices_set_in_the_environment_win_and_make_any_model_priced(self) -> None:
        with with_prices(gemini_price_input_per_million=Decimal("1"), gemini_price_output_per_million=Decimal("2"),
                         gemini_price_per_thousand_searches=Decimal("10")):
            self.assertEqual(cost_micros("some-other-model", 1000, 1000, searches=3), (1000 + 2000 + 30_000, True))
            self.assertEqual(cost_micros(MODEL, 1000, 0), (1000, True))  # beats the built-in price too

    def test_missing_token_counts_count_as_zero_and_halves_round_up(self) -> None:
        self.assertEqual(cost_micros(MODEL, None, None), (0, True))
        with with_prices(gemini_price_input_per_million=Decimal("0.5"), gemini_price_output_per_million=Decimal("0"),
                         gemini_price_per_thousand_searches=Decimal("0")):
            self.assertEqual(cost_micros("x", 1, 0)[0], 1)  # 0.5 micro-dollars rounds up

    def test_money_is_shown_with_six_decimals(self) -> None:
        self.assertEqual((dollars(0), dollars(569), dollars(56_000), dollars(1_234_567)), ("$0.000000", "$0.000569", "$0.056000", "$1.234567"))


class PriceSettingsTests(SimpleTestCase):
    def test_defaults(self) -> None:
        values = Configurations.from_reader(BASE.get)
        self.assertEqual((values.gemini_price_input_per_million, values.gemini_price_output_per_million,
                          values.gemini_price_per_thousand_searches, values.gemini_free_searches_per_month), (None, None, None, 5000))

    def test_the_three_prices_are_read_as_exact_decimals(self) -> None:
        values = Configurations.from_reader({**BASE, "GEMINI_PRICE_INPUT_PER_MILLION": "0.30", "GEMINI_PRICE_OUTPUT_PER_MILLION": "2.5",
                                             "GEMINI_PRICE_PER_THOUSAND_SEARCHES": "14", "GEMINI_FREE_SEARCHES_PER_MONTH": "0"}.get)
        self.assertEqual((values.gemini_price_input_per_million, values.gemini_price_output_per_million), (Decimal("0.30"), Decimal("2.5")))
        self.assertEqual(values.gemini_free_searches_per_month, 0)

    def test_a_half_set_price_list_is_refused(self) -> None:
        for given in ("GEMINI_PRICE_INPUT_PER_MILLION", "GEMINI_PRICE_OUTPUT_PER_MILLION", "GEMINI_PRICE_PER_THOUSAND_SEARCHES"):
            with self.subTest(given=given), self.assertRaisesMessage(ImproperlyConfigured, "must all be set together"):
                Configurations.from_reader({**BASE, given: "1"}.get)

    def test_prices_must_be_plain_numbers_of_zero_or_more(self) -> None:
        for bad in ("abc", "-1", "NaN", "Infinity", "1,5"):
            with self.subTest(bad=bad), self.assertRaises(ImproperlyConfigured):
                Configurations.from_reader({**BASE, "GEMINI_PRICE_INPUT_PER_MILLION": bad, "GEMINI_PRICE_OUTPUT_PER_MILLION": "1",
                                            "GEMINI_PRICE_PER_THOUSAND_SEARCHES": "1"}.get)


class GeminiTokenTests(SimpleTestCase):
    def provider(self, usage):
        result = response(candidate())
        result.usage_metadata = usage
        return GeminiProvider(api_key="k", model=MODEL, client=ClientStub(result))

    def test_search_results_fed_back_count_as_input_and_thinking_counts_as_output(self) -> None:
        usage = SimpleNamespace(prompt_token_count=100, candidates_token_count=40, tool_use_prompt_token_count=700, thoughts_token_count=25)
        answer = self.provider(usage).search("q")
        self.assertEqual((answer.tokens_in, answer.tokens_out), (800, 65))
        plain = self.provider(usage).generate("q")
        self.assertEqual((plain.tokens_in, plain.tokens_out), (800, 65))

    def test_fields_the_provider_leaves_out_count_as_zero_and_no_usage_at_all_is_unknown(self) -> None:
        only = SimpleNamespace(prompt_token_count=100, candidates_token_count=40, tool_use_prompt_token_count=None, thoughts_token_count=None)
        self.assertEqual((self.provider(only).search("q").tokens_in, self.provider(only).search("q").tokens_out), (100, 40))
        none = self.provider(None).search("q")
        self.assertEqual((none.tokens_in, none.tokens_out), (None, None))


class GatewayCostLogTests(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        ProviderConfig.objects.create(provider_code=PROVIDER_CODE, is_enabled=True)
        self.priced = FakeProvider(
            answers=[GroundedAnswer(outcome=QueryOutcome.FOUND, text="t", citations=found("t", ("https://a.example", "a.example")).citations,
                                    search_queries=("one", "two"), model=MODEL, tokens_in=1000, tokens_out=200)],
            texts=[TextAnswer(outcome=QueryOutcome.FOUND, text="{}", model=MODEL, tokens_in=1196, tokens_out=84)],
        )
        self.priced.model = MODEL
        self.run_ = ResearchRuns.start(self.company.pk, self.user.pk) or ResearchRun.objects.create(
            company=self.company, objective="x", max_source_queries=5, requested_by=self.user)
        self.gateway = ResearchGateway(self.priced)

    def test_a_plain_call_records_its_run_prompt_tokens_and_cost(self) -> None:
        self.gateway.ask_text("PROMPT-TEXT", run=self.run_, label="identity.extract_facts")
        row = ProviderCallLog.objects.get()
        self.assertEqual((row.run_id, row.kind, row.prompt_label, row.tokens_in, row.tokens_out, row.searches), (self.run_.pk, "TEXT", "identity.extract_facts", 1196, 84, 0))
        self.assertEqual((row.cost_micros, row.is_priced), (569, True))

    def test_a_grounded_search_is_charged_per_search_the_model_ran_not_per_prompt(self) -> None:
        self.gateway.ask("PROMPT-TEXT", run=self.run_, label="channels.retailers")
        row = ProviderCallLog.objects.get()
        # two searches (28000) + 1000 x 0.30 + 200 x 2.50 = 28800
        self.assertEqual((row.kind, row.searches, row.cost_micros), ("SEARCH", 2, 28_800))

    def test_a_failed_call_costs_nothing(self) -> None:
        failing = FakeProvider(texts=[TextAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429, model=MODEL)])
        failing.model = MODEL
        ResearchGateway(failing).ask_text("q", run=self.run_, label="x")
        row = ProviderCallLog.objects.get()
        self.assertEqual((row.tokens_in, row.tokens_out, row.cost_micros, row.is_priced), (None, None, 0, True))

    def test_an_unknown_model_is_marked_unpriced_not_free(self) -> None:
        other = FakeProvider(texts=[TextAnswer(outcome=QueryOutcome.FOUND, text="{}", model="mystery", tokens_in=500, tokens_out=50)])
        other.model = "mystery"
        ResearchGateway(other).ask_text("q", run=self.run_, label="x")
        row = ProviderCallLog.objects.get()
        self.assertEqual((row.tokens_in, row.cost_micros, row.is_priced), (500, 0, False))

    def test_the_label_is_cut_to_the_column_and_the_log_never_holds_the_prompt(self) -> None:
        self.gateway.ask_text("PROMPT-TEXT with Example Co", run=self.run_, label="x" * 100)
        row = ProviderCallLog.objects.get()
        self.assertEqual(len(row.prompt_label), 60)
        for private in ("PROMPT-TEXT", "Example Co"):
            self.assertNotIn(private, f"{row.prompt_label}{row.request_summary}{row.endpoint_name}")

    def test_the_database_refuses_a_cost_without_a_known_price(self) -> None:
        self.gateway.ask_text("q", run=self.run_, label="x")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProviderCallLog.objects.update(cost_micros=5, is_priced=False)

    def test_the_cost_line_in_the_server_log_has_the_label_and_amount_but_no_text(self) -> None:
        with self.assertLogs(level="INFO") as logged:
            self.gateway.ask_text("PROMPT-TEXT", run=self.run_, label="identity.extract_facts")
        line = "\n".join(logged.output)
        self.assertIn("label=identity.extract_facts", line)
        self.assertIn("cost_micros=569", line)
        self.assertNotIn("PROMPT-TEXT", line)


class RunCostTests(ResearchTestCase):
    def log(self, run, label, kind, tokens_in=None, tokens_out=None, searches=0, micros=0, priced=True):
        return ProviderCallLog.objects.create(
            provider_code=PROVIDER_CODE, endpoint_name="fake", outcome="FOUND", duration_ms=1, run=run, kind=kind, prompt_label=label,
            tokens_in=tokens_in, tokens_out=tokens_out, searches=searches, cost_micros=micros, is_priced=priced,
        )

    def runs(self):
        first = ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.user, status="CANCELLED", finished_at=datetime.now(timezone.utc))
        second = ResearchRun.objects.create(company=self.company, objective="y", max_source_queries=5, requested_by=self.user)
        return first, second

    def test_calls_are_grouped_by_prompt_in_the_order_they_were_first_used(self) -> None:
        first, second = self.runs()
        self.log(first, "identity.home_page", CallKind.FETCH)
        self.log(first, "identity.extract_facts", CallKind.TEXT, 1000, 100, micros=550)
        self.log(first, "identity.home_page", CallKind.FETCH)
        self.log(first, "identity.extract_facts", CallKind.TEXT, 500, 50, micros=275)
        self.log(second, "other", CallKind.TEXT, 9, 9, micros=999)  # another run: not counted
        cost = run_cost(first.pk)
        self.assertEqual([(p.label, p.kind, p.calls, p.tokens_in, p.tokens_out, p.cost_micros) for p in cost.prompts],
                         [("identity.home_page", "FETCH", 2, 0, 0, 0), ("identity.extract_facts", "TEXT", 2, 1500, 150, 825)])
        self.assertEqual(cost.total_micros, 825)

    def test_searches_and_unpriced_calls_are_totalled_separately(self) -> None:
        first, _ = self.runs()
        self.log(first, "a", CallKind.SEARCH, 100, 10, searches=3, micros=42_000)
        self.log(first, "b", CallKind.TEXT, 100, 10, micros=0, priced=False)
        self.log(first, "c", CallKind.FETCH, priced=True)
        cost = run_cost(first.pk)
        self.assertEqual((cost.searches, cost.unpriced_calls, cost.total_micros), (3, 1, 42_000))

    def test_only_paid_calls_that_were_answered_can_be_unpriced(self) -> None:
        first, _ = self.runs()
        self.log(first, "page", CallKind.FETCH, priced=False)  # a page read is free whatever the flag says
        self.log(first, "failed", CallKind.TEXT, None, None, priced=False)  # a call that failed used no tokens: nothing to price
        self.log(first, "answered", CallKind.TEXT, 10, 1, priced=False)
        self.assertEqual(run_cost(first.pk).unpriced_calls, 1)

    def test_a_run_with_no_calls_has_an_empty_report(self) -> None:
        first, _ = self.runs()
        cost = run_cost(first.pk)
        self.assertEqual((cost.prompts, cost.total_micros), ([], 0))

    def test_month_to_date_counts_only_searches_since_the_first_of_the_month(self) -> None:
        first, _ = self.runs()
        days = {"last month": datetime(2026, 10, 31, 23, 59, tzinfo=timezone.utc), "first moment": datetime(2026, 11, 1, tzinfo=timezone.utc),
                "this month": datetime(2026, 11, 20, 12, tzinfo=timezone.utc)}
        for label, when in days.items():
            row = self.log(first, label, CallKind.SEARCH, searches=5 if label == "last month" else 2)
            ProviderCallLog.objects.filter(pk=row.pk).update(created_at=when)
        odd = self.log(first, "not a search", CallKind.TEXT, searches=9)  # only SEARCH rows count, whatever their number says
        ProviderCallLog.objects.filter(pk=odd.pk).update(created_at=days["this month"])
        self.assertEqual(month_to_date_searches(datetime(2026, 11, 25, tzinfo=timezone.utc)), 4)  # 2 + 2, not last month's 5 or the odd 9
        self.assertEqual(costs_module.month_start(datetime(2026, 11, 25, 8, 30, tzinfo=timezone.utc)), datetime(2026, 11, 1, tzinfo=timezone.utc))

class CostsCommandTests(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_ = ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.user)

    def log(self, label, kind, searches=0, micros=0, tokens=(None, None)):
        return ProviderCallLog.objects.create(
            provider_code=PROVIDER_CODE, endpoint_name="fake", outcome="FOUND", duration_ms=1, run=self.run_, kind=kind, prompt_label=label,
            tokens_in=tokens[0], tokens_out=tokens[1], searches=searches, cost_micros=micros, is_priced=True,
        )

    def run_command(self, **options) -> str:
        out = io.StringIO()
        call_command("research_costs", stdout=out, **options)
        return out.getvalue()

    def test_it_reports_by_day_prompt_and_run_and_the_free_allowance(self) -> None:
        self.log("identity.extract_facts", CallKind.TEXT, micros=550, tokens=(1000, 100))
        self.log("channels.retailers", CallKind.SEARCH, searches=2, micros=28_000, tokens=(500, 50))
        with with_prices(), mock.patch.object(costs_module, "configurations", replace(configurations, gemini_free_searches_per_month=1)), \
                mock.patch("tradepilot_apps.research.management.commands.research_costs.configurations", replace(configurations, gemini_free_searches_per_month=1, gemini_model=MODEL)):
            report = self.run_command()
        for expected in ("Last 7 day(s):", "By day:", "2 calls  $0.028550", "By prompt:", "channels.retailers", "identity.extract_facts",
                         f"run {self.run_.pk}", "Grounded searches since", ": 2 of 1 free this month", "Billable at list price: 1 searches, about $0.014000"):
            self.assertIn(expected, report)

    def test_one_run_can_be_shown_alone(self) -> None:
        self.log("identity.extract_facts", CallKind.TEXT, micros=550, tokens=(1000, 100))
        report = self.run_command(run=self.run_.pk)
        self.assertIn(f"Run {self.run_.pk}:", report)
        self.assertIn("TOTAL", report)
        self.assertNotIn("By day", report)
        with self.assertRaisesMessage(CommandError, "No calls are recorded for run 999999"):
            self.run_command(run=999999)

    def test_an_empty_log_says_so(self) -> None:
        self.assertIn("No research calls recorded.", self.run_command())

    def test_the_period_must_be_at_least_a_day(self) -> None:
        with self.assertRaises(CommandError):
            self.run_command(days=0)

    def test_calls_older_than_the_period_are_left_out(self) -> None:
        old = self.log("old.prompt", CallKind.TEXT, micros=999_999)
        ProviderCallLog.objects.filter(pk=old.pk).update(created_at=datetime.now(timezone.utc) - timedelta(days=30))
        self.assertNotIn("old.prompt", self.run_command(days=7))
        self.assertIn("old.prompt", self.run_command(days=60))


class ContextTiesCallsToTheRunTests(ResearchTestCase):
    def test_a_search_and_a_plain_call_made_by_a_step_both_carry_its_run_step_and_label(self) -> None:
        self.provider.model = MODEL
        self.register(AgentType.IDENTITY, before=lambda context: context.generate("plain", label="test.text"), asks=1)
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        self.deliver_all()
        step = ResearchStep.objects.get(run=run)
        rows = {row.kind: row for row in ProviderCallLog.objects.all()}
        self.assertEqual({k: (r.run_id, r.step_id, r.prompt_label) for k, r in rows.items()},
                         {"TEXT": (run.pk, step.pk, "test.text"), "SEARCH": (run.pk, step.pk, "test.search")})

    def test_a_handler_has_to_name_its_prompt(self) -> None:
        from tradepilot_apps.research.services.handlers import StepContext

        context = StepContext(SimpleNamespace(company_id=1), None, None, None, lambda grounded: "OK")
        with self.assertRaises(TypeError):
            context.generate("no label")
        with self.assertRaises(TypeError):
            context.ask("no label")


class IdentityCostsEndToEndTests(ResearchTestCase):
    """The real step, labelled calls: every prompt and page of a run is on the bill with its own label."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        make_definition("identity.company_name")
        make_definition("identity.website_domain", data_type=DataType.URL)
        make_definition("company.country", data_type=DataType.COUNTRY)

    def test_every_call_of_a_run_carries_the_run_the_step_and_a_fixed_label(self) -> None:
        from tradepilot_apps.research.services.runner import StepRunner

        HANDLERS[AgentType.IDENTITY] = IdentityHandler()
        company = Company.create("Park Life Designs", self.user.pk)
        self.provider.model = MODEL
        answers = [text('{"domains": ["parklifedesigns.com"]}'), text(reply())]
        self.provider._respond_text = lambda prompt: answers.pop(0)
        self.provider._respond = lambda prompt: GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model=MODEL)  # the search finds nothing
        reader = FakeReader({HOME: home_page(), ABOUT: make_page(ABOUT, title="About", text="Founded in 2012.")})
        runner = StepRunner(ResearchGateway(self.provider, require_enabled=False), self.guard, reader=reader)
        run = ResearchRuns.start(company.pk, self.user.pk)
        while self.queue.sent:
            runner.run(self.queue.sent.pop(0)[0])
        rows = list(ProviderCallLog.objects.filter(run=run).order_by("call_id"))
        self.assertEqual([(r.kind, r.prompt_label) for r in rows],
                         [("SEARCH", "identity.find_domain_search"), ("SEARCH", "identity.find_domain_search.nudge"), ("TEXT", "identity.find_domain"),
                          ("TEXT", "identity.extract_facts")])
        step = ResearchStep.objects.get(run=run)
        self.assertTrue(all(r.step_id == step.pk for r in rows))
        self.assertEqual(run_cost(run.pk).total_micros, sum(r.cost_micros for r in rows))
        self.assertEqual(sum(r.cost_micros for r in rows), 2 * 550)  # two plain answers of 1000 in / 100 out at the 3.5 price; the search ran none
        for row in rows:
            self.assertNotIn("Park Life", f"{row.prompt_label}{row.request_summary}")
