from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.common.models import ComplianceStatus, SourceType
from tradepilot_apps.companies.services.dashboard import LEAD_SOURCE_KEY, Dashboard, _percent
from tradepilot_apps.dictionary.models import DataType, FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import Source
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.companies.tests.test_pipeline_api import PipelineTestCase
from tradepilot_apps.evidence.services import sales_rules
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, SuggestionState
from tradepilot_apps.scoring.models import OpportunityScore, ScoredByType, ScoringConfig
from tradepilot_apps.scoring.tests.base import even_weights

DASHBOARD = "companies-dashboard-get"


class DashboardTestCase(PipelineTestCase):
    def setUp(self) -> None:
        super().setUp()
        Company.remove(self.company.pk)  # the shared fixture company would count as a prospect

    def dashboard(self, **query) -> dict:
        response = self.get(DASHBOARD, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]

    def config(self, thresholds=None) -> ScoringConfig:
        draft = ScoringConfig.objects.create(version=1, weights=even_weights(), formula_description="Synthetic", priority_thresholds=thresholds)
        return ScoringConfig.activate(draft.pk, self.admin)

    def score(self, company: Company, value: int, config: ScoringConfig, kind: str = ScoredByType.SYSTEM) -> None:
        OpportunityScore.record(company_id=company.pk, config_id=config.pk, scored_by_type=kind, overall_score=value, explanation="x",
                                scored_by=self.admin if kind == ScoredByType.MANUAL else None,
                                components=[{"dimension": "COMPANY_FIT", "value": value, "rationale": "r"}])

    def age(self, company: Company, days: int) -> None:
        Company.objects.filter(pk=company.pk).update(created_at=timezone.now() - timedelta(days=days))


class EmptyAndAccessTests(DashboardTestCase):
    def test_with_nothing_stored_totals_are_zero_and_unknowns_are_null(self) -> None:
        data = self.dashboard()
        self.assertEqual(data["prospects"], {"total": 0, "atStartOfMonth": 0, "changePercent": None})
        self.assertEqual(data["highIntent"], {"threshold": None, "count": None, "shareOfProspects": None})
        self.assertEqual((data["priorityAccounts"], data["recentProspects"], data["contacts"], data["waitingSuggestions"]), ([], [], 0, 0))
        self.assertEqual(data["followUps"], {"open": 0, "overdue": 0})
        self.assertIsNone(data["pipeline"]["open"]["totalValue"])
        self.assertEqual(len(data["pipeline"]["stages"]), 7)

    def test_any_signed_in_role_reads_and_signed_out_is_refused(self) -> None:
        for email in ("admin@example.com", "manager@example.com", "other.sales@example.com"):
            self.sign_in_as(email)
            self.assertEqual(self.get(DASHBOARD).status_code, 200)
        self.sign_out()
        self.assertEqual(self.get(DASHBOARD).status_code, 401)

    def test_bad_parameters(self) -> None:
        for query in ({"top": 0}, {"top": 21}, {"top": "x"}):
            with self.subTest(query=query):
                self.assertEqual(self.get(DASHBOARD, **query).status_code, 400)

    def test_it_only_reads(self) -> None:
        self.assertEqual(self.client.post("/api/v1/companies/dashboard/get/", {}, format="json").status_code, 405)


class ProspectTests(DashboardTestCase):
    def test_change_since_the_start_of_the_month(self) -> None:
        for number in range(4):
            self.age(self.company_(f"Old {number}"), 70)
        self.company_("New one")
        self.company_("New two")
        self.assertEqual(self.dashboard()["prospects"], {"total": 6, "atStartOfMonth": 4, "changePercent": 50.0})

    def test_a_deactivated_company_is_not_counted_anywhere(self) -> None:
        gone = self.company_("Gone")
        self.company_("Kept")
        Company.remove(gone.pk)
        self.assertEqual(self.dashboard()["prospects"]["total"], 1)

    def test_a_company_deactivated_since_is_not_in_the_start_of_month_count(self) -> None:
        old = self.company_("Old and gone")
        self.age(old, 70)
        self.age(self.company_("Old and kept"), 70)
        Company.remove(old.pk)
        self.assertEqual(self.dashboard()["prospects"], {"total": 1, "atStartOfMonth": 1, "changePercent": 0.0})

    def test_percent_has_no_answer_without_a_base(self) -> None:
        self.assertIsNone(_percent(5, 0))
        self.assertEqual(_percent(3, 4), -25.0)


class PipelineTests(DashboardTestCase):
    def test_open_totals_leave_out_won_and_lost_and_match_the_pipeline_screen(self) -> None:
        for name, stage, value in (("A", "Research", "100"), ("B", "Negotiation", "50.50"), ("C", "Won", "1000"), ("D", "Lost", "7")):
            company = self.company_(name)
            self.assertEqual(self.save(company, sales_rules.STAGE_KEY, stage).status_code, 200)
            self.assertEqual(self.save(company, sales_rules.VALUE_KEY, value).status_code, 200)
        self.assertEqual(self.save(Company.objects.get(display_name="B"), sales_rules.PROBABILITY_KEY, 50).status_code, 200)
        data = self.dashboard()["pipeline"]
        self.assertEqual((data["open"]["count"], data["open"]["totalValue"], data["open"]["weightedValue"]), (2, 150.5, 25.25))
        self.assertEqual(data["stages"], self.summary()["stages"])
        self.assertEqual(data["noStage"], self.summary()["noStage"])

    def test_an_old_stage_text_is_not_calculated_with(self) -> None:
        company = self.company_("Old text")
        self.old(company, sales_rules.STAGE_KEY, "Sample sent")
        self.old(company, sales_rules.VALUE_KEY, "900")
        data = self.dashboard()["pipeline"]
        self.assertEqual((data["open"]["count"], data["open"]["totalValue"], data["unrecognised"]["count"]), (0, None, 1))


class HighIntentAndPriorityTests(DashboardTestCase):
    def test_high_intent_follows_the_active_configurations_high_threshold(self) -> None:
        config = self.config({"HIGH": 70, "MEDIUM": 40})
        for name, value in (("Top", 94), ("Edge", 70), ("Below", 69)):
            self.score(self.company_(name), value, config)
        self.company_("Unscored")
        self.assertEqual(self.dashboard()["highIntent"], {"threshold": 70, "count": 2, "shareOfProspects": 50.0})

    def test_without_a_high_threshold_nothing_is_counted(self) -> None:
        self.score(self.company_("Scored"), 99, self.config(None))
        self.assertEqual(self.dashboard()["highIntent"], {"threshold": None, "count": None, "shareOfProspects": None})

    def test_a_threshold_that_is_not_a_number_is_ignored(self) -> None:
        config = self.config({"HIGH": "70"})
        self.score(self.company_("Scored"), 99, config)
        self.assertIsNone(self.dashboard()["highIntent"]["count"])
        ScoringConfig.objects.filter(pk=config.pk).update(priority_thresholds={"HIGH": True})
        self.assertIsNone(self.dashboard()["highIntent"]["count"])

    def test_a_threshold_with_no_companies_counts_zero_and_has_no_share(self) -> None:
        self.config({"HIGH": 70})
        self.assertEqual(self.dashboard()["highIntent"], {"threshold": 70, "count": 0, "shareOfProspects": None})

    def test_without_an_active_configuration_nothing_is_counted(self) -> None:
        self.company_("Plain")
        self.assertIsNone(self.dashboard()["highIntent"]["count"])

    def test_priority_accounts_are_the_highest_current_scores_limited_by_top(self) -> None:
        config = self.config({"HIGH": 70})
        for name, value in (("Alpha", 55), ("Bravo", 91), ("Charlie", 91), ("Delta", 30)):
            self.score(self.company_(name), value, config)
        self.company_("Unscored")
        names = [row["displayName"] for row in self.dashboard()["priorityAccounts"]]
        self.assertEqual(names, ["Bravo", "Charlie", "Alpha", "Delta"])
        self.assertEqual([row["displayName"] for row in self.dashboard(top=2)["priorityAccounts"]], ["Bravo", "Charlie"])

    def test_a_manual_score_is_the_current_one_and_is_labelled(self) -> None:
        config = self.config({"HIGH": 70})
        company = self.company_("Hand scored", owner_id=self.manager.pk)
        self.score(company, 90, config)
        self.score(company, 40, config, ScoredByType.MANUAL)
        row = self.dashboard()["priorityAccounts"][0]
        self.assertEqual((row["score"], row["scoreType"], row["ownerName"]), (40, "MANUAL", "Manager"))


class RecentAndCountTests(DashboardTestCase):
    def test_recent_prospects_are_the_newest_first(self) -> None:
        for days, name in ((30, "Oldest"), (10, "Middle"), (1, "Newest")):
            self.age(self.company_(name), days)
        rows = self.dashboard(top=2)["recentProspects"]
        self.assertEqual([row["displayName"] for row in rows], ["Newest", "Middle"])
        self.assertIn("createdAt", rows[0])

    def test_contacts_follow_ups_and_suggestions(self) -> None:
        company = self.company_("Busy")
        Contact.create(company.pk, "Jo Buyer", self.admin.pk)
        open_item = Action.create(company.pk, "Call", "FOLLOW_UP", self.admin.pk, status="OPEN", assigned_to_id=self.admin.pk,
                                  due_at=timezone.now() + timedelta(days=2))
        late = Action.create(company.pk, "Late", "FOLLOW_UP", self.admin.pk, status="OPEN", assigned_to_id=self.admin.pk,
                             due_at=timezone.now() + timedelta(days=1))
        Action.objects.filter(pk=late.pk).update(due_at=timezone.now() - timedelta(days=1))
        Action.create(company.pk, "Draft", "FOLLOW_UP", self.admin.pk)
        Action.objects.filter(pk=open_item.pk).update(status="IN_PROGRESS")
        Action.create(company.pk, "Another", "FOLLOW_UP", self.admin.pk, status="OPEN", assigned_to_id=self.admin.pk,
                      due_at=timezone.now() + timedelta(days=3))
        for number, state in enumerate((SuggestionState.SUGGESTED, SuggestionState.SUGGESTED)):
            ActionSuggestion.objects.create(company=company, suggestion_type="NEXT_ACTION", title="t", rationale="r", generated_by="g",
                                            dedupe_key=f"k{number}", state=state)
        data = self.dashboard()
        self.assertEqual((data["contacts"], data["followUps"], data["waitingSuggestions"]), (1, {"open": 3, "overdue": 1}, 2))

    def test_a_deactivated_company_takes_its_contacts_and_suggestions_out(self) -> None:
        company = self.company_("Hidden")
        Contact.create(company.pk, "Jo Buyer", self.admin.pk)
        ActionSuggestion.objects.create(company=company, suggestion_type="NEXT_ACTION", title="t", rationale="r", generated_by="g", dedupe_key="k")
        Company.remove(company.pk)
        data = self.dashboard()
        self.assertEqual((data["contacts"], data["waitingSuggestions"]), (0, 0))


LEAD_SOURCES = ["IMPORT", "MANUAL_ENTRY", "RESEARCH", "TRADE_FAIR", "REFERRAL", "OTHER"]


class ProspectsBySourceTests(DashboardTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.lead = make_definition(LEAD_SOURCE_KEY, data_type=DataType.ENUM, enum_values=LEAD_SOURCES, owner_type=OwnerType.SALES,
                                   module="INTERNAL_RELATIONSHIP")

    def source(self, company: Company, value: str) -> None:
        ProfileService.set_value(company, self.lead, value, actor=self.admin)

    def by_source(self) -> dict:
        return self.dashboard()["prospectsBySource"]

    def test_every_allowed_value_is_counted_in_dictionary_order_with_zeros(self) -> None:
        for name, value in (("A", "IMPORT"), ("B", "IMPORT"), ("C", "REFERRAL"), ("D", None)):
            company = self.company_(name)
            if value:
                self.source(company, value)
        data = self.by_source()
        self.assertEqual(data["bySource"], [{"value": value, "count": {"IMPORT": 2, "REFERRAL": 1}.get(value, 0)} for value in LEAD_SOURCES])
        self.assertEqual((data["days"], data["total"], data["notSet"]), (30, 4, 1))

    def test_only_companies_created_in_the_last_30_days_count(self) -> None:
        recent, old = self.company_("Recent"), self.company_("Old")
        self.source(recent, "TRADE_FAIR")
        self.source(old, "TRADE_FAIR")
        self.age(recent, 29)
        self.age(old, 31)
        data = self.by_source()
        self.assertEqual((data["total"], data["notSet"], data["bySource"][3]), (1, 0, {"value": "TRADE_FAIR", "count": 1}))

    def test_a_deactivated_company_is_not_counted(self) -> None:
        company = self.company_("Gone")
        self.source(company, "OTHER")
        Company.remove(company.pk)
        data = self.by_source()
        self.assertEqual((data["total"], sum(item["count"] for item in data["bySource"])), (0, 0))

    def test_a_value_resting_only_on_a_restricted_source_counts_as_not_set(self) -> None:
        company = self.company_("Hidden")
        source = Source.objects.create(source_type=SourceType.NEWS_PRESS, url="https://r.example", title="t",
                                       compliance_status=ComplianceStatus.RESTRICTED)
        EvidenceIntake.add_claim(company=company, definition=self.lead, value="REFERRAL", source_type=SourceType.NEWS_PRESS,
                                 source=source, supporting_evidence="q", entered_by=self.admin)
        data = self.by_source()
        self.assertEqual((data["total"], data["notSet"], data["bySource"][4]["count"]), (1, 1, 0))

    def test_a_value_no_longer_allowed_counts_as_not_set(self) -> None:
        company = self.company_("Old value")
        self.source(company, "OTHER")
        FieldDefinition.objects.filter(pk=self.lead.pk).update(enum_values=["IMPORT", "REFERRAL"])
        data = self.by_source()
        self.assertEqual((data["bySource"], data["notSet"]), ([{"value": "IMPORT", "count": 0}, {"value": "REFERRAL", "count": 0}], 1))

    def test_without_the_dictionary_field_nothing_is_listed_and_everything_is_not_set(self) -> None:
        self.company_("Any")
        FieldDefinition.objects.filter(pk=self.lead.pk).delete()
        data = self.by_source()
        self.assertEqual((data["bySource"], data["total"], data["notSet"]), ([], 1, 1))


class ShapeAndCostTests(DashboardTestCase):
    def test_the_answer_has_exactly_these_keys(self) -> None:
        self.assertEqual(set(self.dashboard()), {"currency", "prospects", "prospectsBySource", "highIntent", "pipeline", "priorityAccounts",
                                                 "recentProspects", "contacts", "followUps", "waitingSuggestions"})

    def test_the_number_of_queries_does_not_grow_with_the_companies(self) -> None:
        config = self.config({"HIGH": 70})
        first = self.company_("First")
        self.score(first, 80, config)
        self.save(first, sales_rules.STAGE_KEY, "Qualified")
        with CaptureQueriesContext(connection) as before:
            Dashboard.get(5)
        for number in range(6):
            company = self.company_(f"More {number}")
            self.score(company, 50 + number, config)
            self.save(company, sales_rules.STAGE_KEY, "Qualified")
        with CaptureQueriesContext(connection) as after:
            Dashboard.get(5)
        self.assertEqual(len(after), len(before))

    def test_nothing_private_is_returned(self) -> None:
        company = self.company_("Private Co", primary_domain="private.example")
        Contact.create(company.pk, "Secret Person", self.admin.pk, email="secret@private.example")
        text = str(self.dashboard())
        for word in ("Secret Person", "secret@private.example", "private.example"):
            self.assertNotIn(word, text)

