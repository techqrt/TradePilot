from django.test import override_settings
from django.urls import reverse

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.research.models import ProviderConfig, ResearchRun, ResearchStep, RunStatus, StepStatus
from tradepilot_apps.research.providers.gateway import PROVIDER_CODE
from tradepilot_apps.research.services import runs as runs_module
from tradepilot_apps.research.services.handlers import HANDLERS
from tradepilot_apps.research.tests.helpers import ResearchSwitchedOn

RUN_KEYS = {"runId", "companyId", "companyName", "status", "stopReason", "lane", "identityConfidenceAtStart", "identityConfidenceAtEnd",
            "identityOverrideReason", "maxSourceQueries", "queriesUsed", "maxGroundedQueries", "groundedQueriesUsed", "requestedById", "requestedByName",
            "startedAt", "finishedAt", "createdAt", "updatedAt", "criteriaId", "criteriaName", "criteriaQuestions", "criteriaDepth",
            "criteriaEvidenceThreshold", "criteriaRecencyDays", "criteriaSources"}
STEP_KEYS = {"stepId", "agentType", "position", "status", "attempts", "queriesUsed", "addedEvidence", "failureCode", "startedAt", "finishedAt"}


class RunApiTestCase(ResearchSwitchedOn, CompaniesApiTestCase):
    """Signed in as SALES, who created `self.company`. Research is switched on the way a configured server has it."""

    def setUp(self) -> None:
        super().setUp()
        self.prepare_research()
        self.company = self.make_company("Park Life Designs")

    def switch_on(self, **changes) -> None:
        self.switch_research_on(**changes)

    def start_run(self, company: Company | None = None, **payload):
        return self.post("research-run-create", {"company_id": (company or self.company).pk, **payload})

    def run_of(self, response) -> dict:
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["data"]


class RunAccessTests(RunApiTestCase):
    def test_every_route_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for name, method in (("research-run-create", "post"), ("research-run-get", "get"), ("research-run-get-all", "get"), ("research-run-cancel", "put")):
            with self.subTest(route=name):
                self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 401)

    def test_each_route_answers_only_its_own_verb(self) -> None:
        for name, wrong in (("research-run-create", "get"), ("research-run-get", "post"), ("research-run-get-all", "delete"), ("research-run-cancel", "post")):
            with self.subTest(route=name):
                self.assertEqual(getattr(self.client, wrong)(reverse(name)).status_code, 405)


class CreateRunTests(RunApiTestCase):
    def test_a_run_is_created_with_its_steps_and_the_first_one_is_sent(self) -> None:
        data = self.run_of(self.start_run())
        self.assertEqual((data["companyId"], data["status"], data["lane"], data["requestedById"]), (self.company.pk, "PLANNED", "INTERACTIVE", self.user.pk))
        self.assertEqual([(step["position"], step["agentType"], step["status"]) for step in data["steps"]],
                         [(1, "IDENTITY", "READY"), (2, "COMPANY", "PENDING")])
        self.assertEqual(len(self.queue.sent), 1)
        self.assertEqual(data["cost"], {"estimatedUsd": "$0.000000", "searches": 0, "unpricedCalls": 0})
        self.assertEqual(data["queriesUsed"], 0)
        self.assertGreaterEqual(data["maxSourceQueries"], 1)

    def test_the_response_has_exactly_the_documented_fields(self) -> None:
        data = self.run_of(self.start_run())
        self.assertEqual(set(data), RUN_KEYS | {"steps", "cost"})
        self.assertEqual(set(data["steps"][0]), STEP_KEYS)

    def test_a_person_asking_does_not_need_the_automatic_switch(self) -> None:
        self.switch_on(research_auto_on_create=False)
        self.assertEqual(self.start_run().status_code, 201)

    def test_the_override_reason_is_kept_on_the_run(self) -> None:
        data = self.run_of(self.start_run(identity_override_reason="  Testing the steps on a known brand  "))
        self.assertEqual(data["identityOverrideReason"], "Testing the steps on a known brand")
        self.assertEqual(ResearchRun.objects.get(pk=data["runId"]).identity_override_reason, "Testing the steps on a known brand")

    def test_no_override_means_null(self) -> None:
        self.assertIsNone(self.run_of(self.start_run())["identityOverrideReason"])

    def test_a_blank_override_reason_is_refused(self) -> None:
        response = self.start_run(identity_override_reason="   ")
        self.assertEqual(response.status_code, 400)
        self.assertIn("identity_override_reason", self.errors(response))
        self.assertFalse(ResearchRun.objects.exists())

    def test_an_unknown_company_is_404(self) -> None:
        self.assertEqual(self.post("research-run-create", {"company_id": 99999}).status_code, 404)

    def test_a_deactivated_company_is_404(self) -> None:
        Company.remove(self.company.pk)
        self.assertEqual(self.start_run().status_code, 404)

    def test_a_missing_company_id_is_a_field_error(self) -> None:
        response = self.post("research-run-create", {})
        self.assertEqual(response.status_code, 400)
        self.assertIn("company_id", self.errors(response))

    def test_a_person_who_is_not_creator_owner_or_manager_is_refused(self) -> None:
        self.sign_in_as("other.sales@example.com")
        response = self.start_run()
        self.assertEqual(response.status_code, 403)
        self.assertFalse(ResearchRun.objects.exists())

    def test_the_sales_owner_a_manager_and_an_admin_may_ask(self) -> None:
        owned = Company.create("Owned Co", self.user.pk, owner_id=self.other_sales.pk)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.start_run(owned).status_code, 201)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.start_run().status_code, 201)
        self.sign_in_as("admin@example.com")
        third = self.make_company("Third Co")
        self.assertEqual(self.start_run(third).status_code, 201)

    def test_a_second_request_while_a_run_is_active_is_a_conflict(self) -> None:
        self.start_run()
        response = self.start_run()
        self.assertEqual(response.status_code, 409)
        self.assertIn("already active", response.json()["message"])
        self.assertEqual(ResearchRun.objects.filter(company=self.company).count(), 1)

    def test_a_finished_run_can_be_followed_by_a_new_one(self) -> None:
        first = self.run_of(self.start_run())
        self.put("research-run-cancel", {"run_id": first["runId"]})
        second = self.run_of(self.start_run())
        self.assertNotEqual(first["runId"], second["runId"])

    def test_it_says_why_research_cannot_start(self) -> None:
        cases = {
            "no key": lambda: self.switch_on(gemini_api_key=None),
            "no model": lambda: self.switch_on(gemini_model=""),
            "provider off": lambda: ProviderConfig.objects.update(is_enabled=False),
            "no steps": lambda: HANDLERS.clear(),
        }
        for label, break_it in cases.items():
            with self.subTest(case=label):
                break_it()
                response = self.start_run()
                self.assertEqual(response.status_code, 409, response.content)
                self.assertIn("Research cannot start now", response.json()["message"])
                self.assertFalse(ResearchRun.objects.exists())
                self.setUp()

    def test_no_queue_is_a_conflict_with_its_reason(self) -> None:
        with override_settings(RESEARCH_QUEUE_AVAILABLE=False):
            response = self.start_run()
        self.assertEqual(response.status_code, 409)
        self.assertIn("no queue is configured", response.json()["message"])

    def test_the_daily_limit_is_a_conflict(self) -> None:
        self.switch_on(research_max_runs_per_user_per_day=1)
        self.assertEqual(self.start_run().status_code, 201)
        response = self.start_run(self.make_company("Another Co"))
        self.assertEqual(response.status_code, 409)
        self.assertIn("daily research limit", response.json()["message"])

    def test_no_company_data_or_reason_reaches_the_log(self) -> None:
        with self.assertLogs(level="DEBUG") as logs:
            self.start_run(identity_override_reason="A private reason about Park Life Designs")
        text = "\n".join(logs.output)
        self.assertNotIn("Park Life", text)
        self.assertNotIn("private reason", text)
        self.assertIn("Research run requested", text)


class GetRunTests(RunApiTestCase):
    def test_a_run_shows_its_steps_in_order_with_their_progress(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        ResearchStep.objects.filter(run_id=run_id, position=1).update(status=StepStatus.FAILED, failure_code="PROVIDER_UNAVAILABLE", attempts=3,
                                                                    finished_at=self.company.created_at)
        response = self.get("research-run-get", run_id=run_id)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(response.json()["message"], "Research run fetched")
        self.assertEqual([step["position"] for step in data["steps"]], [1, 2])
        self.assertEqual((data["steps"][0]["status"], data["steps"][0]["failureCode"], data["steps"][0]["attempts"]), ("FAILED", "PROVIDER_UNAVAILABLE", 3))
        self.assertEqual(set(data), RUN_KEYS | {"steps", "cost"})

    def test_it_reports_the_calls_used_against_the_budget_and_the_cost(self) -> None:
        from tradepilot_apps.research.models import CallKind, ProviderCallLog

        run_id = self.run_of(self.start_run())["runId"]
        ResearchRun.objects.filter(pk=run_id).update(queries_used=3, grounded_queries_used=1)
        ProviderCallLog.objects.create(provider_code=PROVIDER_CODE, endpoint_name="x:search", status_code=200, outcome="FOUND", duration_ms=5, run_id=run_id,
                                       kind=CallKind.SEARCH, prompt_label="test.search", searches=1, cost_micros=14000, is_priced=True)
        data = self.get("research-run-get", run_id=run_id).json()["data"]
        self.assertEqual((data["queriesUsed"], data["groundedQueriesUsed"]), (3, 1))
        self.assertEqual(data["cost"], {"estimatedUsd": "$0.014000", "searches": 1, "unpricedCalls": 0})

    def test_an_unknown_run_is_404(self) -> None:
        self.assertEqual(self.get("research-run-get", run_id=99999).status_code, 404)

    def test_a_run_of_a_deactivated_company_is_404(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        Company.remove(self.company.pk)
        self.assertEqual(self.get("research-run-get", run_id=run_id).status_code, 404)

    def test_any_signed_in_person_may_read_a_run(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.get("research-run-get", run_id=run_id).status_code, 200)

    def test_a_missing_run_id_is_a_field_error(self) -> None:
        response = self.get("research-run-get")
        self.assertEqual(response.status_code, 400)
        self.assertIn("run_id", self.errors(response))


class ListRunsTests(RunApiTestCase):
    def make_runs(self) -> list[int]:
        ids = []
        for name in ("Alpha Co", "Bravo Co", "Charlie Co"):
            ids.append(self.run_of(self.start_run(self.make_company(name)))["runId"])
        return ids

    def listed(self, **params) -> list[int]:
        response = self.get("research-run-get-all", **params)
        self.assertEqual(response.status_code, 200, response.content)
        return [row["runId"] for row in response.json()["data"]["data"]]

    def test_newest_first_and_without_steps(self) -> None:
        ids = self.make_runs()
        response = self.get("research-run-get-all")
        self.assertEqual([row["runId"] for row in response.json()["data"]["data"]], ids[::-1])
        self.assertEqual(set(response.json()["data"]["data"][0]), RUN_KEYS)
        self.assertEqual(response.json()["message"], "Research runs fetched")

    def test_it_filters_by_company_status_and_lane(self) -> None:
        first, second, third = self.make_runs()
        ResearchRuns = runs_module.ResearchRuns
        ResearchRuns.cancel(second)
        company_id = ResearchRun.objects.get(pk=first).company_id
        self.assertEqual(self.listed(company_id=company_id), [first])
        self.assertEqual(self.listed(status="CANCELLED"), [second])
        self.assertEqual(self.listed(status="PLANNED"), [third, first])
        self.assertEqual(self.listed(lane="BULK"), [])
        self.assertEqual(len(self.listed(lane="INTERACTIVE")), 3)

    def test_blank_filters_mean_not_sent(self) -> None:
        self.make_runs()
        self.assertEqual(len(self.listed(status="", lane="")), 3)

    def test_unknown_filter_values_are_refused(self) -> None:
        self.assertEqual(self.get("research-run-get-all", status="NOPE").status_code, 400)
        self.assertEqual(self.get("research-run-get-all", lane="NOPE").status_code, 400)
        self.assertEqual(self.get("research-run-get-all", filter_key="password", filter_value="x").status_code, 400)

    def test_a_company_that_is_gone_is_404_and_its_runs_are_hidden(self) -> None:
        first, _, _ = self.make_runs()
        company_id = ResearchRun.objects.get(pk=first).company_id
        Company.remove(company_id)
        self.assertEqual(self.get("research-run-get-all", company_id=company_id).status_code, 404)
        self.assertNotIn(first, self.listed())

    def test_paging_and_sorting(self) -> None:
        ids = self.make_runs()
        response = self.get("research-run-get-all", limit=2, sort_by="runId", sort_order="asc")
        data = response.json()["data"]
        self.assertEqual([row["runId"] for row in data["data"]], ids[:2])
        self.assertEqual(data["totalCount"], 3)
        self.assertEqual(self.get("research-run-get-all", limit=2, page_num=3).status_code, 400)

    def test_the_company_name_is_shown_but_cannot_be_sorted_on(self) -> None:
        self.make_runs()
        response = self.get("research-run-get-all", values="runId,companyName")
        self.assertEqual({row["companyName"] for row in response.json()["data"]["data"]}, {"Alpha Co", "Bravo Co", "Charlie Co"})
        self.assertEqual(self.get("research-run-get-all", sort_by="companyName").status_code, 400)


class CancelRunTests(RunApiTestCase):
    def test_the_person_who_asked_can_cancel_and_the_steps_are_skipped(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        response = self.put("research-run-cancel", {"run_id": run_id})
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["status"], data["stopReason"]), ("CANCELLED", "cancelled by a person"))
        self.assertIsNotNone(data["finishedAt"])
        self.assertEqual({step["status"] for step in data["steps"]}, {"SKIPPED"})
        self.assertEqual(response.json()["message"], "Research run cancelled")

    def test_a_cancelled_run_does_nothing_when_its_queued_step_arrives(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        self.put("research-run-cancel", {"run_id": run_id})
        handler = HANDLERS[AgentType.IDENTITY]
        step_id = ResearchStep.objects.get(run_id=run_id, position=1).pk
        from tradepilot_apps.research.providers.fake import FakeProvider
        from tradepilot_apps.research.providers.gateway import ResearchGateway
        from tradepilot_apps.research.services.limits import LocalStore, ProviderGuard
        from tradepilot_apps.research.services.runner import StepRunner

        StepRunner(ResearchGateway(FakeProvider(), require_enabled=False), ProviderGuard(LocalStore(), 1000)).run(step_id)
        self.assertEqual(handler.calls, [])

    def test_a_run_that_has_ended_cannot_be_cancelled_again(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        self.put("research-run-cancel", {"run_id": run_id})
        response = self.put("research-run-cancel", {"run_id": run_id})
        self.assertEqual(response.status_code, 409)
        self.assertIn("already ended", response.json()["message"])
        self.assertEqual(ResearchRun.objects.get(pk=run_id).status, RunStatus.CANCELLED)

    def test_a_finished_run_is_not_rewritten(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        runs_module.ResearchRuns.finish(run_id, RunStatus.STOPPED_NO_PROGRESS, "no new evidence in the last two steps")
        self.assertEqual(self.put("research-run-cancel", {"run_id": run_id}).status_code, 409)
        self.assertEqual(ResearchRun.objects.get(pk=run_id).status, RunStatus.STOPPED_NO_PROGRESS)

    def test_a_stranger_cannot_cancel_but_a_manager_can(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.put("research-run-cancel", {"run_id": run_id}).status_code, 403)
        self.assertEqual(ResearchRun.objects.get(pk=run_id).status, RunStatus.PLANNED)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.put("research-run-cancel", {"run_id": run_id}).status_code, 200)

    def test_the_creator_of_the_company_can_cancel_a_run_someone_else_asked_for(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        ResearchRun.objects.filter(pk=run_id).update(requested_by=self.other_sales)  # asked by another person
        self.assertEqual(self.put("research-run-cancel", {"run_id": run_id}).status_code, 200)

    def test_the_sales_owner_of_the_company_can_cancel(self) -> None:
        owned = Company.create("Owned Co", self.user.pk, owner_id=self.other_sales.pk)
        run_id = self.run_of(self.start_run(owned))["runId"]
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.put("research-run-cancel", {"run_id": run_id}).status_code, 200)

    def test_an_unknown_run_is_404_and_a_missing_id_is_400(self) -> None:
        self.assertEqual(self.put("research-run-cancel", {"run_id": 99999}).status_code, 404)
        self.assertEqual(self.put("research-run-cancel", {}).status_code, 400)

    def test_cancelling_leaves_evidence_alone(self) -> None:
        run_id = self.run_of(self.start_run())["runId"]
        from tradepilot_apps.evidence.models import EvidenceClaim

        before = EvidenceClaim.objects.count()
        self.put("research-run-cancel", {"run_id": run_id})
        self.assertEqual(EvidenceClaim.objects.count(), before)
