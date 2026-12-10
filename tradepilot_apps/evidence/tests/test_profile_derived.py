from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import OwnerType
from tradepilot_apps.evidence.services.profile_read import RUN_FIELDS, SCORE_FIELDS
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.evidence.tests.test_profile_api import ProfileApiTestCase
from tradepilot_apps.research.models import ResearchRun, RunStatus
from tradepilot_apps.scoring.models import OpportunityScore, ScoredByType, ScoringConfig
from tradepilot_apps.scoring.tests.base import even_weights

DIMENSIONS = {"COMPANY_FIT": 61, "PRODUCT_FIT": 72, "GROWTH_TRIGGER": 35, "DECISION_MAKER_ACCESS": 20, "DATA_EVIDENCE_CONFIDENCE": 44}


class DerivedProfileFieldTests(ProfileApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        for key in (*SCORE_FIELDS, *RUN_FIELDS):
            make_definition(key, module="OPPORTUNITY_SALES_RECOMMENDATION", owner_type=OwnerType.DERIVED, allow_user_entry=False)
        draft = ScoringConfig.objects.create(version=1, weights=even_weights(), formula_description="Synthetic")
        cls.config = ScoringConfig.activate(draft.pk, cls.admin)

    def score(self, overall, tier=None, kind=ScoredByType.SYSTEM, dimensions=None, company=None, at=None) -> OpportunityScore:
        components = [{"dimension": name, "value": value, "rationale": "r", **({} if value is not None else {"insufficient_data_reason": "none"})}
                      for name, value in (dimensions or DIMENSIONS).items()]
        score = OpportunityScore.record(company_id=(company or self.company).pk, config_id=self.config.pk, scored_by_type=kind,
                                        overall_score=overall, priority_tier=tier, explanation="x", components=components,
                                        scored_by=self.admin if kind == ScoredByType.MANUAL else None)
        if at is not None:  # scores are never edited by the app; a test may backdate one
            OpportunityScore.objects.filter(pk=score.pk).update(computed_at=at)
        return score

    def research_run(self, status, finished=None, created=None) -> ResearchRun:
        run = ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.admin, status=status,
                                         started_at=finished and finished - timedelta(minutes=1), finished_at=finished)
        if created:
            ResearchRun.objects.filter(pk=run.pk).update(created_at=created)
        return run

    def values(self) -> dict:
        fields = self.fields()
        return {key: (fields[key]["value"], fields[key]["verificationStatus"]) for key in (*SCORE_FIELDS, *RUN_FIELDS)}

    def test_without_a_score_or_a_run_every_field_is_unknown(self) -> None:
        self.assertEqual(set(self.values().values()), {(None, None)})

    def test_the_current_score_and_its_dimensions_fill_the_score_fields_as_inferred(self) -> None:
        self.score(66, "MEDIUM")
        found = self.values()
        self.assertEqual({key: found[key] for key in SCORE_FIELDS}, {
            "opportunity.opportunity_score": (66, "INFERRED"), "opportunity.sales_priority": ("MEDIUM", "INFERRED"),
            "opportunity.account_fit_score": (61, "INFERRED"), "opportunity.product_fit_score": (72, "INFERRED"),
            "opportunity.buying_signal_score": (35, "INFERRED"), "opportunity.decision_maker_accessibility_score": (20, "INFERRED"),
            "opportunity.research_confidence": (44, "INFERRED"),
        })
        self.assertIsNone(self.fields()["opportunity.opportunity_score"]["confidence"])

    def test_a_persons_score_wins_over_a_later_system_score(self) -> None:
        self.score(40, kind=ScoredByType.MANUAL, at=timezone.now() - timedelta(days=1))
        self.score(90)
        self.assertEqual(self.values()["opportunity.opportunity_score"], (40, "INFERRED"))

    def test_the_dimensions_come_from_the_current_score_only(self) -> None:
        self.score(40, kind=ScoredByType.MANUAL, dimensions={"COMPANY_FIT": 10, "PRODUCT_FIT": 12}, at=timezone.now() - timedelta(days=1))
        self.score(90)  # a later system score with other dimension values
        found = self.values()
        self.assertEqual((found["opportunity.account_fit_score"], found["opportunity.product_fit_score"], found["opportunity.buying_signal_score"]),
                         ((10, "INFERRED"), (12, "INFERRED"), (None, None)))

    def test_the_latest_system_score_is_used_when_nobody_scored_by_hand(self) -> None:
        self.score(30, at=timezone.now() - timedelta(days=1))
        self.score(55)
        self.assertEqual(self.values()["opportunity.opportunity_score"], (55, "INFERRED"))

    def test_a_dimension_without_enough_data_and_a_missing_tier_stay_unknown(self) -> None:
        self.score(None, dimensions={"COMPANY_FIT": None, "PRODUCT_FIT": 50})
        found = self.values()
        self.assertEqual((found["opportunity.opportunity_score"], found["opportunity.sales_priority"], found["opportunity.account_fit_score"],
                          found["opportunity.buying_signal_score"], found["opportunity.product_fit_score"]),
                         ((None, None), (None, None), (None, None), (None, None), (50, "INFERRED")))

    def test_another_companys_score_is_never_shown(self) -> None:
        self.score(80, company=Company.create("Other Co", self.admin.pk))
        self.assertEqual(self.values()["opportunity.opportunity_score"], (None, None))

    def test_the_latest_run_that_was_not_cancelled_gives_the_research_fields(self) -> None:
        now = timezone.now()
        self.research_run(RunStatus.STOPPED_THRESHOLDS_MET, finished=now - timedelta(days=2), created=now - timedelta(days=3))
        self.research_run(RunStatus.FAILED, finished=now - timedelta(days=1), created=now - timedelta(days=2))
        self.research_run(RunStatus.CANCELLED, finished=now, created=now - timedelta(hours=1))
        found = self.values()
        self.assertEqual(found["opportunity.research_status"], ("FAILED", "INFERRED"))
        self.assertEqual(found["opportunity.last_researched_date"], ((now - timedelta(days=1)).isoformat(), "INFERRED"))

    def test_a_run_still_going_has_a_status_but_no_date(self) -> None:
        self.research_run(RunStatus.RUNNING)
        found = self.values()
        self.assertEqual((found["opportunity.research_status"], found["opportunity.last_researched_date"]), (("RUNNING", "INFERRED"), (None, None)))

    def test_the_number_of_queries_does_not_grow_with_scores_or_runs(self) -> None:
        self.score(50)
        self.research_run(RunStatus.FAILED, finished=timezone.now())
        with CaptureQueriesContext(connection) as small:
            self.profile()
        for _ in range(5):
            self.score(60)
            self.research_run(RunStatus.FAILED, finished=timezone.now())
        with CaptureQueriesContext(connection) as large:
            self.profile()
        self.assertEqual(len(small), len(large))
