import io
from dataclasses import replace
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError

from tradepilot.config import Secret, configurations
from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.common.models import AgentType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import DataType, FieldDefinition
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.agents.identity import IdentityHandler
from tradepilot_apps.research.management.commands import research_company as command_module
from tradepilot_apps.research.models import ProviderConfig, ResearchRun
from tradepilot_apps.research.providers import gateway as gateway_module
from tradepilot_apps.research.providers.gateway import build_provider as real_build_provider
from tradepilot_apps.research.providers.website import WebsiteReader
from tradepilot_apps.research.providers.fake import FakeProvider, text
from tradepilot_apps.research.services import limits as limits_module
from tradepilot_apps.research.services.handlers import HANDLERS
from tradepilot_apps.research.services import trigger as trigger_module
from tradepilot_apps.research.services.limits import LocalStore
from tradepilot_apps.research.services.trigger import not_ready_reason
from tradepilot_apps.research.tests.helpers import ResearchTestCase
from tradepilot_apps.research.tests.test_identity import reply
from tradepilot_apps.research.tests.test_website import PUBLIC, Site, resolver

SITE_HTML = (
    '<html><head><title>Park Life Designs | Wall art</title></head><body><h1>Park Life Designs</h1><a href="/about">About us</a>'
    '<p>Park Life Designs is a design studio in Austin, Texas. We supply wall art and planters to retailers.</p></body></html>'
)


class ResearchCompanyCommandTests(ResearchTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        make_definition("identity.company_name")
        make_definition("identity.website_domain", data_type=DataType.URL)
        make_definition("company.country", data_type=DataType.COUNTRY)

    def setUp(self) -> None:
        super().setUp()
        HANDLERS[AgentType.IDENTITY] = IdentityHandler()
        self.target = Company.create("Park Life Designs", self.user.pk, primary_domain="parklifedesigns.com", country_code="US")
        self.provider = FakeProvider(respond_text=lambda prompt: text(reply()))
        # The real reader and fetcher over a fake network: pages are logged, robots.txt is read, addresses are checked.
        html = {"content-type": "text/html"}
        self.site = Site({"/": (200, html, SITE_HTML), "/about": (200, html, "<html><body>Founded in 2012.</body></html>")})
        self.reader = WebsiteReader(self.site.fetcher(resolver=resolver({"parklifedesigns.com": [PUBLIC]})))
        for patch in (
            mock.patch.object(command_module, "build_provider", return_value=self.provider),
            mock.patch.object(gateway_module, "build_provider", return_value=self.provider),
            mock.patch("tradepilot_apps.research.providers.website.WebsiteReader", return_value=self.reader),
            mock.patch.object(limits_module, "_local_store", LocalStore()),
            mock.patch.object(command_module.time, "sleep"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def run_command(self, *args, **options) -> str:
        out = io.StringIO()
        call_command("research_company", *args, stdout=out, **options)
        return out.getvalue()

    def test_it_researches_one_company_and_prints_what_happened(self) -> None:
        report = self.run_command(self.target.pk)
        for expected in ("Company %d: Park Life Designs" % self.target.pk, "STOPPED_NO_PROGRESS (identity not confirmed (75 of 95))",
                         "Identity confidence: 75 (needs 95)", "1. IDENTITY: DONE", "Calls used: 1 of 80 (grounded searches 0 of 80)",
                         "Found (3 claims):", "identity.website_domain = https://parklifedesigns.com", "quote:", "Open gaps (",
                         "Cost of each prompt", "identity.home_page", "identity.extra_page", "identity.extract_facts", "TOTAL"):
            self.assertIn(expected, report)
        self.assertEqual(EvidenceClaim.objects.filter(company=self.target).count(), 3)

    def test_it_works_without_the_enabled_switch_or_the_queue_or_the_auto_switch(self) -> None:
        self.assertFalse(ProviderConfig.objects.exists())
        with mock.patch.object(trigger_module, "configurations", replace(configurations, research_auto_on_create=False)):
            self.assertIsNotNone(not_ready_reason())
        self.run_command(self.target.pk)
        self.assertEqual(ResearchRun.objects.get().status, "STOPPED_NO_PROGRESS")

    def test_each_prompt_is_listed_with_its_tokens_and_cost_and_the_total_adds_up(self) -> None:
        self.provider.model = "gemini-3.5-flash-lite"  # a model with a known price
        report = self.run_command(self.target.pk)
        # the fake answer reports 1000 tokens in and 100 out: 1000 x 0.30 + 100 x 2.50 = 550 micro-dollars
        self.assertRegex(report, r"identity\.extract_facts\s+TEXT\s+1\s+1000 / 100\s+0\s+\$0\.000550")
        self.assertRegex(report, r"identity\.home_page\s+FETCH\s+1\s+-\s+0\s+\$0\.000000")
        self.assertRegex(report, r"TOTAL\s+3\s+1000 / 100\s+0\s+\$0\.000550")
        self.assertNotIn("WARNING", report)

    def test_a_model_with_no_known_price_is_flagged_not_priced_at_zero_silently(self) -> None:
        report = self.run_command(self.target.pk)  # the fake model has no price
        self.assertIn("WARNING: 1 paid call(s) used a model with no known price", report)
        self.assertIn("GEMINI_PRICE_INPUT_PER_MILLION", report)

    def test_the_grounded_allowance_can_be_set_for_this_run_only(self) -> None:
        self.run_command(self.target.pk, max_grounded=0)
        self.assertEqual(ResearchRun.objects.get().max_grounded_queries, 0)
        self.assertIsNone(configurations.max_grounded_calls_per_run)

    def test_a_reason_lets_the_run_continue_past_the_identity_check_and_is_shown(self) -> None:
        report = self.run_command(self.target.pk, continue_despite_identity="Testing the profile steps")
        self.assertIn("Continued past the identity check on a person's reason: Testing the profile steps", report)
        self.assertEqual(ResearchRun.objects.get().identity_override_reason, "Testing the profile steps")
        self.assertIn("STOPPED_THRESHOLDS_MET", report)  # without the reason it stops: "identity not confirmed"

    def test_the_reason_may_not_be_blank(self) -> None:
        for blank in ("", "   "):
            with self.assertRaisesMessage(CommandError, "needs a reason"):
                self.run_command(self.target.pk, continue_despite_identity=blank)
        self.assertEqual(ResearchRun.objects.count(), 0)

    def test_it_refuses_clearly_when_it_cannot_run(self) -> None:
        with self.assertRaisesMessage(CommandError, "No active company has id 999999"):
            self.run_command(999999)
        gone = Company.create("Gone Co", self.user.pk)
        Company.remove(gone.pk)
        with self.assertRaises(CommandError):
            self.run_command(gone.pk)
        with self.assertRaisesMessage(CommandError, "No such active user"):
            self.run_command(self.target.pk, user_email="nobody@example.com")
        User.objects.filter(role=UserRole.ADMIN).update(is_active=False)
        with self.assertRaisesMessage(CommandError, "no active ADMIN"):
            self.run_command(self.target.pk)
        self.assertEqual(ResearchRun.objects.count(), 0)

    def test_without_a_key_it_says_what_to_set(self) -> None:
        off = replace(gateway_module.configurations, gemini_api_key=Secret(""))
        with mock.patch.object(command_module, "build_provider", real_build_provider), \
                mock.patch.object(gateway_module, "configurations", off), self.assertRaisesMessage(CommandError, "GEMINI_API_KEY"):
            self.run_command(self.target.pk)

    def test_without_the_dictionary_it_says_how_to_load_it(self) -> None:
        FieldDefinition.objects.all().delete()
        with self.assertRaises(CommandError) as raised:
            self.run_command(self.target.pk)
        self.assertIn("load_field_dictionary", str(raised.exception))
        self.assertIn("identity.company_name", str(raised.exception))
        self.assertEqual(ResearchRun.objects.count(), 0)

    def test_the_daily_caps_still_apply(self) -> None:
        self.configure(research_max_runs_per_user_per_day=1)
        with mock.patch.object(command_module, "ResearchRuns", wraps=command_module.ResearchRuns):
            self.run_command(self.target.pk)
            other = Company.create("Second Co", self.user.pk)
            with self.assertRaisesMessage(CommandError, "No run was started"):
                self.run_command(other.pk)

    def test_a_provider_that_keeps_failing_ends_the_run_as_failed_after_waiting_between_tries(self) -> None:
        from tradepilot_apps.common.models import QueryOutcome
        from tradepilot_apps.research.providers.base import TextAnswer

        self.provider._respond_text = lambda prompt: TextAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)
        report = self.run_command(self.target.pk)
        self.assertIn("Run 1: FAILED (step 1 (IDENTITY) failed: RATE_LIMITED)", report)
        self.assertIn("waiting 60 s (attempt 1)", report)
        self.assertIn("waiting 70 s (attempt 2)", report)  # 120 s of backoff, but the command never waits more than 70 s
        self.assertEqual([call.args[0] for call in command_module.time.sleep.call_args_list], [60, 70])

    def test_a_limiter_that_never_lets_the_run_through_ends_with_a_message_not_a_hang(self) -> None:
        tight = replace(limits_module.configurations, gemini_max_calls_per_minute=1)
        with mock.patch.object(limits_module, "configurations", tight):
            limits_module.default_guard().seconds_to_wait()  # another worker used the only call this minute
            with self.assertRaisesMessage(CommandError, "kept holding the run back"):
                self.run_command(self.target.pk)
        self.assertEqual(command_module.time.sleep.call_count, command_module.MAX_WAIT_ROUNDS)
        self.assertEqual(self.provider.text_prompts, [])

    def test_an_unfinished_run_from_before_is_picked_up_again(self) -> None:
        from tradepilot_apps.research.services.queue import InMemoryRunQueue, use_run_queue

        use_run_queue(InMemoryRunQueue(fail=True))  # the earlier attempt could not be sent
        from tradepilot_apps.research.services.runs import ResearchRuns

        left_over = ResearchRuns.start(self.target.pk, self.user.pk)
        self.assertEqual(left_over.steps.get().enqueued_at, None)
        use_run_queue(None)
        self.run_command(self.target.pk)
        left_over.refresh_from_db()
        self.assertEqual((left_over.status, ResearchRun.objects.count()), ("STOPPED_NO_PROGRESS", 1))
