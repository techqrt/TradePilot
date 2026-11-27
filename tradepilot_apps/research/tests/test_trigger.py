from dataclasses import replace
from unittest import mock

from django.test import override_settings
from django.urls import reverse

from tradepilot.config import Secret, configurations
from tradepilot_apps.common.models import AgentType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.research.models import ProviderConfig, ResearchRun
from tradepilot_apps.research.providers.gateway import PROVIDER_CODE
from tradepilot_apps.research.services import runner as runner_module
from tradepilot_apps.research.services import runs as runs_module
from tradepilot_apps.research.services import trigger as trigger_module
from tradepilot_apps.research.services.handlers import HANDLERS
from tradepilot_apps.research.services.queue import InMemoryRunQueue, use_run_queue
from tradepilot_apps.research.services.trigger import ResearchTrigger, not_ready_reason
from tradepilot_apps.research.tests.helpers import ScriptedHandler


class ResearchOnCreateTests(CompaniesApiTestCase):
    """The company create endpoint, with research switched on or off in each of the four ways it can be off."""

    def setUp(self) -> None:
        super().setUp()
        patch = mock.patch.dict(HANDLERS, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.queue = InMemoryRunQueue()
        use_run_queue(self.queue)
        self.addCleanup(use_run_queue, None)
        self.switch_on()

    def switch_on(self, **changes) -> None:
        values = replace(configurations, gemini_api_key=Secret("synthetic-key"), gemini_model="gemini-test-model", research_auto_on_create=True, **changes)
        for module in (trigger_module, runs_module, runner_module):
            patcher = mock.patch.object(module, "configurations", values)
            patcher.start()
            self.addCleanup(patcher.stop)
        ProviderConfig.objects.update_or_create(provider_code=PROVIDER_CODE, defaults={"is_enabled": True})
        HANDLERS[AgentType.IDENTITY] = ScriptedHandler(AgentType.IDENTITY)
        override = override_settings(RESEARCH_QUEUE_AVAILABLE=True)
        override.enable()
        self.addCleanup(override.disable)

    def create(self, name: str = "Park Life Designs"):
        with self.captureOnCommitCallbacks(execute=True):
            return self.post("companies-company-create", {"display_name": name})

    def test_it_is_ready_only_when_all_five_things_are_in_place(self) -> None:
        self.assertIsNone(not_ready_reason())

    def test_the_automatic_switch_is_off_by_default_and_then_creating_a_company_starts_nothing(self) -> None:
        off = replace(trigger_module.configurations, research_auto_on_create=False)
        with mock.patch.object(trigger_module, "configurations", off), mock.patch.object(runs_module, "configurations", off):
            self.assertIn("RESEARCH_AUTO_ON_CREATE", not_ready_reason())
            response = self.create("Quiet Co")
        self.assertEqual(response.status_code, 201)
        self.assertEqual((ResearchRun.objects.count(), self.queue.sent), (0, []))

    def test_an_automatic_run_carries_the_continue_reason_only_when_the_switch_is_on(self) -> None:
        off = replace(trigger_module.configurations, research_auto_continue_unconfirmed=False)
        with mock.patch.object(trigger_module, "configurations", off):
            plain = self.create("Plain Co")
        self.assertIsNone(ResearchRun.objects.get(company_id=plain.json()["data"]["companyId"]).identity_override_reason)
        on = replace(trigger_module.configurations, research_auto_continue_unconfirmed=True)
        with mock.patch.object(trigger_module, "configurations", on):
            response = self.create("Go On Co")
        run = ResearchRun.objects.get(company_id=response.json()["data"]["companyId"])
        self.assertEqual(run.identity_override_reason, trigger_module.AUTO_CONTINUE_REASON)

    def test_creating_a_company_starts_a_run_after_the_commit(self) -> None:
        response = self.create()
        self.assertEqual(response.status_code, 201, response.content)
        company_id = response.json()["data"]["companyId"]
        run = ResearchRun.objects.get(company_id=company_id)
        self.assertEqual((run.status, run.requested_by_id, run.lane), ("PLANNED", self.user.pk, "INTERACTIVE"))
        self.assertEqual(len(self.queue.sent), 1)

    def test_the_run_is_only_started_when_the_create_has_committed(self) -> None:
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            response = self.post("companies-company-create", {"display_name": "Park Life Designs"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(ResearchRun.objects.count(), 0)  # registered, not yet run
        self.assertEqual(len(callbacks), 1)
        callbacks[0]()
        self.assertEqual(ResearchRun.objects.count(), 1)

    def test_each_way_research_can_be_off_still_creates_the_company_and_no_run(self) -> None:
        cases = {
            "no key": lambda: mock.patch.object(trigger_module, "configurations", replace(trigger_module.configurations, gemini_api_key=Secret(""))),
            "no model": lambda: mock.patch.object(trigger_module, "configurations", replace(trigger_module.configurations, gemini_model="")),
            "no queue": lambda: override_settings(RESEARCH_QUEUE_AVAILABLE=False),
            "no steps": lambda: mock.patch.dict(HANDLERS, clear=True),
        }
        for name, make in cases.items():
            with self.subTest(case=name), make():
                self.assertIsNotNone(not_ready_reason(), name)
                response = self.create(f"Company {name}")
                self.assertEqual(response.status_code, 201, response.content)
                self.assertEqual(ResearchRun.objects.count(), 0)
        ProviderConfig.objects.filter(provider_code=PROVIDER_CODE).update(is_enabled=False)  # not enabled by an ADMIN
        self.assertEqual(self.create("Company disabled").status_code, 201)
        self.assertEqual(ResearchRun.objects.count(), 0)

    def test_a_broken_broker_never_fails_the_create(self) -> None:
        use_run_queue(InMemoryRunQueue(fail=True))
        response = self.create()
        self.assertEqual(response.status_code, 201)
        run = ResearchRun.objects.get()
        self.assertEqual(run.steps.get().enqueued_at, None)  # waiting for the sweeper

    def test_a_crash_while_starting_never_fails_the_create(self) -> None:
        with mock.patch.object(runs_module.ResearchRuns, "start", side_effect=RuntimeError("boom")), self.assertLogs(level="ERROR"):
            response = self.create()
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Company.objects.filter(display_name="Park Life Designs").exists())

    def test_a_crash_while_checking_readiness_never_fails_the_create(self) -> None:
        with mock.patch.object(trigger_module, "not_ready_reason", side_effect=RuntimeError("boom")), self.assertLogs(level="ERROR"):
            response = self.create()
        self.assertEqual(response.status_code, 201)

    def test_a_refused_create_starts_nothing(self) -> None:
        response = self.create("")
        self.assertEqual(response.status_code, 400)
        self.assertEqual((ResearchRun.objects.count(), self.queue.sent), (0, []))

    def test_updating_or_reading_a_company_never_starts_research(self) -> None:
        company = self.make_company("Existing Co")
        with self.captureOnCommitCallbacks(execute=True):
            self.put("companies-company-update", {"company_id": company.pk, "country_code": "GB"})
            self.client.get(reverse("companies-company-get"), {"company_id": company.pk})
        self.assertEqual(ResearchRun.objects.count(), 0)

    def test_the_trigger_logs_ids_only(self) -> None:
        with self.assertLogs(level="DEBUG") as logged:
            self.create("Secret Name Ltd")
        self.assertNotIn("Secret Name", "\n".join(logged.output))

    def test_trigger_object_never_raises(self) -> None:
        ResearchTrigger.company_created(999999, self.user.pk)  # a company that does not exist: ignored quietly
