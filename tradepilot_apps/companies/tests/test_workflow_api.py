from datetime import timedelta

from django.utils import timezone

from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.companies.tests.test_pipeline_api import PipelineTestCase
from tradepilot_apps.evidence.services import sales_rules
from tradepilot_apps.evidence.models import ConflictSet
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.intake.models import ImportBatch
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion
from tradepilot_apps.research.models import QUESTIONS, ResearchCriteria, ResearchGap, ResearchRun
from tradepilot_apps.tanshu.models import TanshuCapability, TanshuProfile

WORKFLOW = "companies-workflow-summary-get"


class WorkflowTestCase(CompaniesApiTestCase):
    def workflow(self) -> dict:
        response = self.get(WORKFLOW)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]

    def run_for(self, company: Company, status: str, **fields) -> ResearchRun:
        return ResearchRun.objects.create(company=company, objective="o", max_source_queries=5, requested_by=self.admin, status=status, **fields)


class EmptyAndAccessTests(WorkflowTestCase):
    def test_with_nothing_stored_every_count_is_zero_and_unknowns_are_null(self) -> None:
        data = self.workflow()
        self.assertEqual(data["tanshuSetup"], {"capabilities": 0, "profileSaved": False})
        self.assertEqual(data["userImport"], {"batches": 0, "processed": 0, "failed": 0, "rowsImported": 0, "lastImportAt": None})
        self.assertEqual(data["entityResolution"], {"resolved": 0, "needsReview": 0, "noCandidates": 0})
        self.assertEqual(data["researchCriteria"], {"saved": 0})
        self.assertEqual(data["sourceEnrichment"], {"activeRuns": 0, "companiesResearched": 0, "companiesNeverResearched": 0,
                                                    "runsFinished": {"days": 30, "count": 0}})
        self.assertEqual(data["evidence"], {"openConflicts": 0, "openGaps": 0})
        self.assertEqual(data["scoring"], {"records": 0, "scored": 0, "pending": 0, "averageScore": None})
        self.assertEqual(data["salesAction"], {"openFollowUps": 0, "overdueFollowUps": 0, "waitingSuggestions": 0, "openPipeline": 0})

    def test_the_answer_has_exactly_these_stages(self) -> None:
        self.assertEqual(set(self.workflow()), {"tanshuSetup", "userImport", "entityResolution", "researchCriteria", "sourceEnrichment",
                                                "evidence", "scoring", "salesAction"})

    def test_any_signed_in_role_reads_and_signed_out_is_refused(self) -> None:
        for email in ("admin@example.com", "manager@example.com", "other.sales@example.com"):
            self.sign_in_as(email)
            self.assertEqual(self.get(WORKFLOW).status_code, 200)
        self.sign_out()
        self.assertEqual(self.get(WORKFLOW).status_code, 401)

    def test_it_is_read_only(self) -> None:
        self.assertEqual(self.client.post("/api/v1/companies/workflow/summary/get/", {}).status_code, 405)


class StageCountTests(WorkflowTestCase):
    def test_setup_counts_active_capabilities_and_the_profile_record(self) -> None:
        TanshuCapability.objects.create(category="Home textiles", product_name="Cotton throw", created_by=self.admin)
        TanshuCapability.objects.create(category="Home textiles", product_name="Old line", created_by=self.admin, is_active=False)
        TanshuProfile.objects.create()
        self.assertEqual(self.workflow()["tanshuSetup"], {"capabilities": 1, "profileSaved": True})

    def test_import_counts_batches_by_status_and_the_rows_imported(self) -> None:
        ImportBatch.objects.create(file_name="a.csv", created_by=self.user, status="PROCESSED", imported_count=7)
        ImportBatch.objects.create(file_name="b.csv", created_by=self.user, status="PROCESSED", imported_count=3)
        ImportBatch.objects.create(file_name="c.csv", created_by=self.user, status="FAILED")
        ImportBatch.objects.create(file_name="e.csv", created_by=self.user, status="FAILED")
        ImportBatch.objects.create(file_name="d.csv", created_by=self.user)
        data = self.workflow()["userImport"]
        self.assertEqual((data["batches"], data["processed"], data["failed"], data["rowsImported"]), (5, 2, 2, 10))
        self.assertIsNotNone(data["lastImportAt"])

    def test_resolution_splits_companies_by_what_is_left_to_decide(self) -> None:
        resolved = self.make_company("Resolved Co")
        Company.objects.filter(pk=resolved.pk).update(identity_confidence=99)
        self.make_company("Waiting Co")
        self.assertEqual(self.workflow()["entityResolution"], {"resolved": 1, "needsReview": 0, "noCandidates": 1})

    def test_criteria_count_skips_deleted_ones(self) -> None:
        keep = ResearchCriteria.create("Keep", self.user.pk, questions=list(QUESTIONS), sources=["WEBSITE_FETCH"], recency="DAYS_90")
        gone = ResearchCriteria.create("Gone", self.user.pk, questions=list(QUESTIONS), sources=["WEBSITE_FETCH"], recency="DAYS_90")
        ResearchCriteria.remove(gone.criteria_id, self.user)
        self.assertEqual(self.workflow()["researchCriteria"], {"saved": 1})
        self.assertIsNotNone(keep)

    def test_enrichment_counts_companies_by_whether_a_run_really_ended(self) -> None:
        done, cancelled, running, never = (self.make_company(name) for name in ("Done", "Cancelled", "Running", "Never"))
        now = timezone.now()
        self.run_for(done, "STOPPED_THRESHOLDS_MET", started_at=now, finished_at=now)
        self.run_for(done, "FAILED", started_at=now, finished_at=now)
        self.run_for(cancelled, "CANCELLED", finished_at=now)
        self.run_for(running, "RUNNING", started_at=now)
        data = self.workflow()["sourceEnrichment"]
        self.assertEqual((data["activeRuns"], data["companiesResearched"], data["companiesNeverResearched"]), (1, 1, 3))
        self.assertEqual(data["runsFinished"]["count"], 3)
        self.assertIsNotNone(never)

    def test_runs_finished_long_ago_are_not_counted_in_the_window(self) -> None:
        company = self.make_company("Old Run")
        old = timezone.now() - timedelta(days=45)
        self.run_for(company, "STOPPED_THRESHOLDS_MET", started_at=old, finished_at=old)
        data = self.workflow()["sourceEnrichment"]
        self.assertEqual((data["companiesResearched"], data["runsFinished"]["count"]), (1, 0))

    def test_evidence_counts_only_open_items_of_active_companies(self) -> None:
        company, hidden = self.make_company("Live"), self.make_company("Hidden")
        for number, target in enumerate((company, hidden)):
            ConflictSet.objects.create(company=target, field_definition=make_definition(f"company.field_{number}"))
            ResearchGap.objects.create(company=target, description="d", reason="UNKNOWN")
        ResearchGap.objects.create(company=company, description="d", reason="UNAVAILABLE", status="RESOLVED")
        Company.remove(hidden.pk)
        self.assertEqual(self.workflow()["evidence"], {"openConflicts": 1, "openGaps": 1})

    def test_sales_counts_follow_ups_suggestions_and_open_pipeline_stages(self) -> None:
        company = self.make_company("Sales Co")
        Action.objects.create(company=company, title="Call", created_by=self.user, assigned_to=self.user, status="OPEN", due_at=timezone.now() - timedelta(days=1))
        Action.objects.create(company=company, title="Started", created_by=self.user, assigned_to=self.user, status="IN_PROGRESS")
        Action.objects.create(company=company, title="Idea", created_by=self.user)
        ActionSuggestion.objects.create(company=company, suggestion_type="NEXT_ACTION", title="Do it", rationale="Asked for pricing", dedupe_key="k", generated_by="t")
        ActionSuggestion.objects.create(company=company, suggestion_type="NEXT_ACTION", title="Skip it", rationale="r", dedupe_key="k2",
                                        generated_by="t", state="DISMISSED", decided_by=self.user, decided_at=timezone.now(), decision_reason="No")
        data = self.workflow()["salesAction"]
        self.assertEqual((data["openFollowUps"], data["overdueFollowUps"], data["waitingSuggestions"], data["openPipeline"]), (2, 1, 1, 0))


class OpenPipelineTests(PipelineTestCase):
    def test_open_pipeline_counts_every_stage_except_won_and_lost(self) -> None:
        for name, stage in (("A", "Research"), ("B", "Negotiation"), ("C", "Won"), ("D", "Lost"), ("E", None)):
            company = self.company_(name)
            if stage:
                self.assertEqual(self.save(company, sales_rules.STAGE_KEY, stage).status_code, 200)
        response = self.get(WORKFLOW)
        self.assertEqual(response.json()["data"]["salesAction"]["openPipeline"], 2)
