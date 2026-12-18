from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.agents.common import ClaimWriter
from tradepilot_apps.research.agents.news_events import trigger_from_events
from tradepilot_apps.research.tests.test_suggestion_timing import TimingTestCase


class TriggerLadderTests(TimingTestCase):
    """The buying trigger worked out from stored data (owner request, 2026-12-18): launch/expansion, a fair not over, the stated window,
    the stated challenge, in that order; no search, same data gives the same answer."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.pain_field = make_definition("opportunity.key_customer_pain_point", label="Pain point")

    def trigger(self):
        trigger_from_events(self.company, self.trigger_field, ClaimWriter(self.company, None, ""))
        return list(EvidenceClaim.objects.filter(company=self.company, field_definition=self.trigger_field, superseded_by__isnull=True))

    def test_a_launch_comes_before_a_fair_and_the_stated_window(self) -> None:
        self.event("Ambiente 2099", "TRADE_FAIR", days_ago=-40)
        self.research(self.urgency_field, "Before spring")
        self.event("Slow feeder bowl", days_ago=5)
        [claim] = self.trigger()
        self.assertEqual((claim.value, claim.verification_status), ("Recent launch: Slow feeder bowl", "INFERRED"))

    def test_a_coming_fair_is_the_trigger_when_there_is_no_recent_launch(self) -> None:
        fair = self.event("Ambiente 2099", "TRADE_FAIR", days_ago=-40)
        [claim] = self.trigger()
        self.assertEqual((claim.value, claim.verification_status, claim.is_ai_generated), ("Trade fair: Ambiente 2099", "INFERRED", False))
        self.assertEqual(claim.source_id, fair.evidence_claims.get().source_id)

    def test_a_fair_that_is_over_or_names_only_earlier_years_is_not_a_trigger(self) -> None:
        self.event("Last year's show", "TRADE_FAIR", days_ago=1)
        self.event("Global Pet Expo, Orlando, 2020", "TRADE_FAIR", days_ago=None)
        self.assertEqual(self.trigger(), [])

    def test_an_undated_fair_without_a_year_counts(self) -> None:
        self.event("Heimtextil", "TRADE_FAIR", days_ago=None)
        [claim] = self.trigger()
        self.assertEqual(claim.value, "Trade fair: Heimtextil")

    def test_the_stated_window_is_used_then_the_stated_challenge(self) -> None:
        self.research(self.pain_field, "Slow shipping from suppliers")
        [claim] = self.trigger()
        self.assertEqual(claim.value, "Challenge: Slow shipping from suppliers")
        EvidenceClaim.objects.filter(pk=claim.pk).delete()
        self.research(self.urgency_field, "Mid-November pre-orders")
        [claim] = self.trigger()
        self.assertEqual(claim.value, "Buying window: Mid-November pre-orders")

    def test_the_trigger_cites_the_page_the_statement_came_from(self) -> None:
        stated = self.research(self.urgency_field, "Before spring")
        [claim] = self.trigger()
        self.assertEqual((claim.source_id, claim.source_type), (stated.source_id, stated.source_type))

    def test_a_statement_from_a_restricted_source_is_not_used(self) -> None:
        self.research(self.urgency_field, "Hidden", source=self.restricted_source())
        self.event("Hidden fair", "TRADE_FAIR", days_ago=-10, source=self.restricted_source())
        self.assertEqual(self.trigger(), [])

    def test_nothing_stored_means_no_trigger(self) -> None:
        self.assertEqual(self.trigger(), [])

    def test_an_existing_trigger_is_never_replaced_and_running_twice_keeps_one(self) -> None:
        self.person_sets(self.trigger_field, "Typed by a person")
        self.research(self.urgency_field, "Before spring")
        [claim] = self.trigger()
        self.assertEqual(claim.value, "Typed by a person")
        EvidenceClaim.objects.filter(pk=claim.pk).delete()
        self.assertEqual(len(self.trigger()), 1)
        self.assertEqual(len(self.trigger()), 1)
