import logging
from unittest import mock

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.notes_actions.models import ActionSuggestion
from tradepilot_apps.research.models import GapReason, ResearchGap, ResearchRun, RunStatus
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.tests.helpers import ResearchTestCase
from tradepilot_apps.scoring.models import OpportunityScore, ScoredByType, ScoringConfig
from tradepilot_apps.scoring.tests.base import even_weights


class ScoreAfterARunTests(ResearchTestCase):
    def activate(self) -> ScoringConfig:
        draft = ScoringConfig.objects.create(version=1, weights=even_weights(), formula_description="Synthetic")
        return ScoringConfig.activate(draft.pk, self.user)

    def start(self, **options) -> ResearchRun:
        for agent in (AgentType.IDENTITY, AgentType.COMPANY):
            self.register(agent, **options)
        return ResearchRuns.start(self.company.pk, self.user.pk)

    def run_to_end(self, **options) -> ResearchRun:
        run = self.start(**options)
        self.deliver_all()
        run.refresh_from_db()
        return run

    def other_run(self, company=None) -> ResearchRun:
        return ResearchRun.objects.create(company=company or self.company, objective="x", max_source_queries=5, requested_by=self.user)

    def test_a_finished_run_stores_one_system_score_linked_to_it(self) -> None:
        config = self.activate()
        run = self.run_to_end()
        [score] = OpportunityScore.objects.all()
        self.assertEqual((score.company_id, score.research_run_id, score.config_id, score.scored_by_type, score.scored_by_id),
                         (self.company.pk, run.pk, config.pk, ScoredByType.SYSTEM, None))
        self.assertEqual(score.components.count(), 11)

    def test_nothing_is_scored_while_the_run_is_still_going(self) -> None:
        self.activate()
        self.start()
        self.assertFalse(OpportunityScore.objects.exists())

    def test_without_an_active_config_the_run_ends_normally_and_nothing_is_scored(self) -> None:
        ScoringConfig.objects.create(version=1, weights=even_weights(), formula_description="Synthetic")  # a DRAFT is not enough
        with self.assertLogs("tradepilot_apps.research.services.runs", level=logging.INFO) as logs:
            run = self.run_to_end()
        self.assertEqual(run.status, RunStatus.STOPPED_THRESHOLDS_MET)
        self.assertFalse(OpportunityScore.objects.exists())
        self.assertIn("no scoring config is ACTIVE", "\n".join(logs.output))
        self.assertFalse([line for line in logs.output if line.startswith("ERROR")])

    def test_a_failed_run_is_scored_too(self) -> None:
        self.activate()
        run = self.other_run()
        ResearchRuns.finish(run.pk, RunStatus.FAILED, "step 1 (IDENTITY) failed: X")
        self.assertEqual(list(OpportunityScore.objects.values_list("research_run_id", flat=True)), [run.pk])

    def test_a_cancelled_run_is_not_scored(self) -> None:
        self.activate()
        run = self.start()
        self.assertTrue(ResearchRuns.cancel(run.pk))
        self.assertFalse(OpportunityScore.objects.exists())

    def test_ending_a_run_twice_scores_it_once(self) -> None:
        self.activate()
        run = self.run_to_end()
        self.assertFalse(ResearchRuns.finish(run.pk, RunStatus.FAILED, "again"))
        self.assertEqual(OpportunityScore.objects.count(), 1)

    def test_each_run_adds_a_score_and_keeps_the_earlier_one(self) -> None:
        self.activate()
        first, second = self.run_to_end(), self.run_to_end()
        self.assertEqual(sorted(OpportunityScore.objects.values_list("research_run_id", flat=True)), [first.pk, second.pk])

    def test_a_deactivated_company_is_skipped_without_an_error(self) -> None:
        self.activate()
        company = Company.create("Gone Co", self.user.pk)
        run = self.other_run(company)
        Company.remove(company.pk)
        with self.assertLogs("tradepilot_apps.research.services.runs", level=logging.INFO) as logs:
            self.assertTrue(ResearchRuns.finish(run.pk, RunStatus.FAILED, "x"))
        self.assertFalse(OpportunityScore.objects.exists())
        self.assertFalse([line for line in logs.output if line.startswith("ERROR")])

    def test_a_scoring_failure_never_changes_how_the_run_ended(self) -> None:
        self.activate()
        ResearchGap.objects.create(company=self.company, description="Needs checking", reason=GapReason.NEEDS_VERIFICATION)
        with mock.patch("tradepilot_apps.scoring.services.scoring_engine.ScoringEngine.score_company", side_effect=RuntimeError("boom")):
            with self.assertLogs(level=logging.ERROR) as logs:
                run = self.run_to_end()
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_THRESHOLDS_MET, "all planned steps finished"))
        self.assertIn("Could not score the company", "\n".join(logs.output))
        self.assertEqual(ActionSuggestion.objects.count(), 1)
        self.assertFalse(OpportunityScore.objects.exists())
