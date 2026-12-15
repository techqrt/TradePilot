"""Apollo's company data comes before the paid questions, and a paid question asks only for what is still empty."""

from types import SimpleNamespace
from unittest import mock

from tradepilot_apps.common.models import QueryOutcome, SourceType
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.research.agents import apollo as agent
from tradepilot_apps.research.agents.common import ClaimWriter, filled_keys, open_gap
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, find_profile
from tradepilot_apps.research.models import GapReason, ResearchGap
from tradepilot_apps.research.providers.base import GroundedAnswer
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.tests.test_apollo import ApolloTestCase, person
from tradepilot_apps.research.tests.test_profile_steps import ProfileStepsTestCase

CITY, STATE = agent.F_CITY, agent.F_STATE
QUESTION = ProfileQuestion("test.profile", lambda facts: "q", (Slot("city", CITY), Slot("state", STATE)))


class Context:
    """What find_profile needs of a step: the run, the model name and `ask`, which records what it was asked for."""

    def __init__(self, run) -> None:
        self.run, self.model, self.asked = run, "m", []

    def ask(self, prompt, label="", fields_asked=0, **_ignored):
        self.asked.append(fields_asked)
        return GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="m")


class EarlyApolloTests(ApolloTestCase):
    def context(self, sources=None):
        return SimpleNamespace(run=None if sources is None else SimpleNamespace(criteria_sources=sources), step=None)

    def test_the_early_call_fetches_company_data_and_jobs_but_buys_no_people(self) -> None:
        self.settings_(people=5)
        self.assertTrue(agent.enrich_company_data(self.context(), self.company))
        self.assertEqual(self.values(CITY), ["Austin"])
        self.assertEqual((len(self.called("enrich")), len(self.called("job_postings")), self.called("people"), self.called("mixed")), (1, 1, [], []))

    def test_the_last_step_then_buys_people_without_buying_the_company_again(self) -> None:
        self.settings_(people=5)
        agent.enrich_company_data(self.context(), self.company)
        self.run_apollo()
        self.assertEqual((len(self.called("enrich")), len(self.called("job_postings"))), (1, 1))
        self.assertTrue(self.called("mixed_people"))

    def test_the_last_step_does_not_store_the_list_items_a_second_time(self) -> None:
        agent.enrich_company_data(self.context(), self.company)
        self.run_apollo()
        for key, count in ((agent.F_KEYWORDS, 2), (agent.F_TECHNOLOGIES, 1), (agent.F_JOBS, 1)):
            self.assertEqual(EvidenceClaim.objects.filter(company=self.company, field_definition=self.fields[key]).count(), count, key)

    def test_a_person_who_left_apollo_out_of_the_run_gets_no_early_call(self) -> None:
        self.assertFalse(agent.enrich_company_data(self.context(["LLM_WEB_SEARCH", "WEBSITE_FETCH"]), self.company))
        self.assertEqual(self.requests, [])
        self.assertTrue(agent.enrich_company_data(self.context(), self.company))  # no criteria: everything allowed

    def test_a_failed_early_call_is_tried_again_by_the_last_step(self) -> None:
        self.status["org"] = 500
        self.assertFalse(agent.enrich_company_data(self.context(), self.company))
        self.assertEqual(CITY and self.values(CITY), [])
        self.status.clear()
        self.assertTrue(self.run_apollo())
        self.assertEqual(self.values(CITY), ["Austin"])

    def test_an_early_call_with_no_known_domain_buys_nothing(self) -> None:
        self.company.primary_domain = None
        self.company.save()
        self.assertFalse(agent.enrich_company_data(self.context(), self.company))
        self.assertEqual(self.requests, [])


class QuestionsAskOnlyForWhatIsEmptyTests(ApolloTestCase):
    def ask(self, run=None):
        context = Context(run)
        find_profile(context, self.company, ClaimWriter(self.company, run, ""), QUESTION, "acme.example")
        return context.asked

    def apollo_claim(self, key, run=None):
        return EvidenceIntake.add_claim(company=self.company, definition=self.fields[key], value="x", source_type=SourceType.ENRICHMENT_APOLLO,
                                        research_run=run)

    def test_nothing_is_asked_when_apollo_filled_every_field(self) -> None:
        self.apollo_claim(CITY)
        self.apollo_claim(STATE)
        self.assertEqual(self.ask(), [])

    def test_only_the_missing_field_is_asked_for(self) -> None:
        self.apollo_claim(CITY)
        self.assertEqual(self.ask(), [1])

    def test_everything_is_asked_when_nothing_is_filled(self) -> None:
        self.assertEqual(self.ask(), [2])

    def test_a_value_bought_in_an_earlier_run_still_counts(self) -> None:
        self.apollo_claim(CITY)  # no run: stored earlier
        self.assertEqual(filled_keys(self.company, None, {CITY, STATE}), {CITY})

    def test_a_website_value_from_an_earlier_run_does_not_count(self) -> None:
        EvidenceIntake.add_claim(company=self.company, definition=self.fields[CITY], value="Dallas", source_type=SourceType.OFFICIAL_COMPANY)
        self.assertEqual(self.ask(), [2])

    def test_a_value_any_step_stored_in_this_run_counts(self) -> None:
        self.register()  # a run needs at least one step
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        self.assertIsNotNone(run)
        EvidenceIntake.add_claim(company=self.company, definition=self.fields[CITY], value="Dallas", source_type=SourceType.OFFICIAL_COMPANY,
                                 research_run=run)
        self.assertEqual(self.ask(run), [1])
        self.assertEqual(filled_keys(self.company, None, {CITY}), set())  # without the run it is a plain earlier website value

    def test_a_replaced_apollo_value_does_not_count(self) -> None:
        first = self.apollo_claim(CITY)
        EvidenceClaim.objects.filter(pk=first.pk).update(superseded_by=self.apollo_claim(STATE))
        self.assertEqual(filled_keys(self.company, None, {CITY, STATE}), {STATE})


class GapsForFilledFieldsTests(ApolloTestCase):
    def test_no_unknown_gap_is_opened_for_a_field_another_source_answered(self) -> None:
        EvidenceIntake.add_claim(company=self.company, definition=self.fields[CITY], value="Austin", source_type=SourceType.ENRICHMENT_APOLLO)
        open_gap(self.company, self.fields[CITY], GapReason.UNKNOWN, "The pages read did not say.", None)
        self.assertFalse(ResearchGap.objects.filter(company=self.company).exists())

    def test_other_reasons_and_empty_fields_still_open_gaps(self) -> None:
        EvidenceIntake.add_claim(company=self.company, definition=self.fields[CITY], value="Austin", source_type=SourceType.ENRICHMENT_APOLLO)
        open_gap(self.company, self.fields[CITY], GapReason.NEEDS_VERIFICATION, "One kind of source.", None)
        open_gap(self.company, self.fields[STATE], GapReason.UNKNOWN, "Not said.", None)
        self.assertEqual(sorted(ResearchGap.objects.values_list("reason", flat=True)), ["NEEDS_VERIFICATION", "UNKNOWN"])


class IdentityStepCallsApolloTests(ProfileStepsTestCase):
    def go_with_apollo(self, **options):
        with mock.patch.object(agent, "enrich_company_data", return_value=False) as early:
            run = self.go(**options)
        return run, early

    def test_a_run_that_goes_on_asks_apollo_once_after_identity(self) -> None:
        run, early = self.go_with_apollo(identity_override_reason="owner checked the site")
        self.assertEqual(early.call_count, 1)
        self.assertEqual(early.call_args.args[1].pk, self.company.pk)

    def test_a_run_that_stops_at_identity_buys_nothing_from_apollo(self) -> None:
        run, early = self.go_with_apollo()
        self.assertIn("identity not confirmed", run.stop_reason or run.message or "")
        self.assertEqual(early.call_count, 0)
