from datetime import timedelta

from django.utils import timezone

from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.events.models import BusinessEvent
from tradepilot_apps.notes_actions.models import ActionSuggestion
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.research.services.suggestion_source import ResearchSuggestionSource
from tradepilot_apps.research.tests.test_suggestion_source import SourceTestCase


class TimingTestCase(SourceTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.launches = make_definition("events.recent_product_launches", label="Recent launches")
        cls.fairs = make_definition("events.recent_trade_fairs", label="Recent trade fairs")
        cls.trigger_field = make_definition("events.buying_trigger", label="Buying trigger")
        cls.urgency_field = make_definition("opportunity.urgency_buying_timing", label="Urgency")

    def event(self, title: str, event_type: str = "PRODUCT_LAUNCH", days_ago: int | None = 10, *, found_days_ago: int = 0,
              source=None, company=None, cited: bool = True) -> BusinessEvent:
        company = company or self.company
        day = timezone.localdate() - timedelta(days=days_ago) if days_ago is not None else None
        event = BusinessEvent.objects.create(company=company, event_type=event_type, title=title, event_date=day)
        if cited:
            field = self.fairs if event_type == "TRADE_FAIR" else self.launches
            event.evidence_claims.add(self.research(field, title, source=source, company=company))
        if found_days_ago:
            BusinessEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - timedelta(days=found_days_ago))
            event.refresh_from_db()
        return event

    def of(self, prefix: str):
        return [draft for draft in self.drafts() if draft.dedupe_key.startswith(prefix)]


class EventRuleTests(TimingTestCase):
    def test_a_recent_dated_event_says_now_is_a_good_time_and_cites_it(self) -> None:
        event = self.event("Kids range launched", days_ago=10)
        [draft] = self.of("rules:event")
        self.assertEqual((draft.suggestion_type, draft.title, draft.priority_hint), ("TIMING", "Good time to reach out: Kids range launched", "HIGH"))
        self.assertEqual((draft.suggested_window, draft.dedupe_key), ("Next 30 days", f"rules:event:{event.pk}"))
        self.assertEqual(draft.evidence_claim_ids, tuple(event.evidence_claims.values_list("pk", flat=True)))
        self.assertIn(f"Product Launch: Kids range launched, reported on {event.event_date.isoformat()}", draft.rationale)

    def test_the_window_edges(self) -> None:
        for days_ago, expected in ((30, "HIGH"), (31, "MEDIUM"), (90, "MEDIUM"), (91, None), (-1, None)):
            with self.subTest(days_ago=days_ago):
                BusinessEvent.objects.all().delete()
                self.event("Launch", days_ago=days_ago)
                found = self.of("rules:event")
                self.assertEqual(found[0].priority_hint if found else None, expected)

    def test_an_undated_event_counts_for_thirty_days_after_it_was_found(self) -> None:
        self.event("New stores", "NEW_STORES", days_ago=None, found_days_ago=29)
        self.event("Old news", "EXPANSION", days_ago=None, found_days_ago=31)
        [draft] = self.of("rules:event")
        self.assertEqual((draft.title, draft.priority_hint), ("Good time to reach out: New stores", "MEDIUM"))
        self.assertIn("recently (no date given)", draft.rationale)

    def test_trade_fairs_and_other_events_are_not_timing(self) -> None:
        self.event("Ambiente", "TRADE_FAIR", days_ago=5)
        self.event("Something", "OTHER", days_ago=5)
        self.assertEqual(self.of("rules:event"), [])

    def test_an_event_backed_only_by_a_restricted_source_is_left_out(self) -> None:
        self.event("Hidden launch", source=self.restricted_source())
        self.assertEqual(self.of("rules:event"), [])

    def test_at_most_three_newest_first(self) -> None:
        for days_ago in (50, 5, 20, 70, 1):
            self.event(f"Launch {days_ago}", days_ago=days_ago)
        self.assertEqual([d.title for d in self.of("rules:event")],
                         ["Good time to reach out: Launch 1", "Good time to reach out: Launch 5", "Good time to reach out: Launch 20"])

    def test_the_newest_comes_first_whether_dated_or_found_today_without_a_date(self) -> None:
        self.event("Dated launch", days_ago=5)
        self.event("Undated news", "EXPANSION", days_ago=None)
        self.assertEqual([d.title for d in self.of("rules:event")],
                         ["Good time to reach out: Undated news", "Good time to reach out: Dated launch"])

    def test_a_claim_of_another_company_linked_to_the_event_is_never_cited(self) -> None:
        from tradepilot_apps.companies.models import Company

        other = Company.create("Other Co", self.admin.pk)
        event = self.event("Launch", cited=False)
        event.evidence_claims.add(self.research(self.launches, "Launch", company=other))
        self.assertEqual(self.of("rules:event"), [])

    def test_events_of_other_companies_are_not_used(self) -> None:
        from tradepilot_apps.companies.models import Company

        self.event("Elsewhere", company=Company.create("Other Co", self.admin.pk))
        self.assertEqual(self.of("rules:event"), [])


class BuyingTriggerRuleTests(TimingTestCase):
    def test_the_researched_trigger_is_a_timing_suggestion_with_the_urgency_as_window(self) -> None:
        trigger = self.research(self.trigger_field, "Opening 20 stores in 2027")
        urgency = self.research(self.urgency_field, "Before the spring season")
        [draft] = self.of("rules:trigger")
        self.assertEqual((draft.suggestion_type, draft.title, draft.priority_hint), ("TIMING", "Buying trigger: Opening 20 stores in 2027", "HIGH"))
        self.assertEqual((draft.suggested_window, draft.evidence_claim_ids), ("Before the spring season", tuple(sorted((trigger.pk, urgency.pk)))))
        self.assertEqual(draft.dedupe_key, f"rules:trigger:{trigger.pk}")

    def test_without_urgency_there_is_no_window(self) -> None:
        trigger = self.research(self.trigger_field, "New buyer hired")
        [draft] = self.of("rules:trigger")
        self.assertEqual((draft.suggested_window, draft.evidence_claim_ids), (None, (trigger.pk,)))

    def test_a_trigger_our_rule_read_from_an_event_gets_no_second_suggestion(self) -> None:
        claim = self.research(self.trigger_field, "Recent launch: a bowl")
        type(claim).objects.filter(pk=claim.pk).update(verification_status="INFERRED")
        self.assertEqual(self.of("rules:trigger"), [])

    def test_a_trigger_from_a_restricted_source_is_not_used(self) -> None:
        self.research(self.trigger_field, "Hidden", source=self.restricted_source())
        self.assertEqual(self.of("rules:trigger"), [])

    def test_a_trigger_a_person_typed_is_not_a_research_finding(self) -> None:
        self.person_sets(self.trigger_field, "Typed by a person")
        self.assertEqual(self.of("rules:trigger"), [])

    def test_a_newer_trigger_replaces_the_old_one_and_gets_its_own_suggestion(self) -> None:
        self.research(self.trigger_field, "Old trigger")
        newer = self.research(self.trigger_field, "Old trigger", source_type="NEWS_PRESS")
        [draft] = self.of("rules:trigger")
        self.assertEqual(draft.dedupe_key, f"rules:trigger:{newer.pk}")

    def test_a_trigger_waiting_in_a_conflict_is_not_used(self) -> None:
        self.conflict(self.trigger_field, values=("Expansion", "Store closures"))
        self.assertEqual(self.of("rules:trigger"), [])


class TradeFairRuleTests(TimingTestCase):
    def test_a_coming_fair_is_an_approach_with_its_date_as_window(self) -> None:
        fair = self.event("Ambiente 2027", "TRADE_FAIR", days_ago=-40)
        [draft] = self.of("rules:fair")
        self.assertEqual((draft.suggestion_type, draft.title, draft.priority_hint), ("APPROACH", "Meet them at Ambiente 2027", "MEDIUM"))
        self.assertEqual((draft.suggested_window, draft.dedupe_key), (fair.event_date.isoformat(), f"rules:fair:{fair.pk}"))
        self.assertTrue(draft.evidence_claim_ids)

    def test_an_undated_fair_counts_and_a_fair_that_is_over_does_not(self) -> None:
        self.event("Heimtextil", "TRADE_FAIR", days_ago=None)
        self.event("Last year's show", "TRADE_FAIR", days_ago=1)
        self.event("Today's show", "TRADE_FAIR", days_ago=0)
        self.assertEqual(sorted(d.title for d in self.of("rules:fair")), ["Meet them at Heimtextil", "Meet them at Today's show"])

    def test_at_most_two_and_a_restricted_only_fair_is_left_out(self) -> None:
        self.event("Hidden fair", "TRADE_FAIR", days_ago=None, source=self.restricted_source())
        for name in ("Fair A", "Fair B", "Fair C"):
            self.event(name, "TRADE_FAIR", days_ago=None)
        self.assertEqual([d.title for d in self.of("rules:fair")], ["Meet them at Fair C", "Meet them at Fair B"])


class ThroughIntakeTests(TimingTestCase):
    def test_below_the_identity_threshold_they_wait_as_research_gaps(self) -> None:
        self.event("Kids range", days_ago=3)
        [item] = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual((item.held_back, item.suggestion.suggestion_type), (True, "RESEARCH_GAP"))
        self.assertEqual(item.suggestion.title, "Resolve identity first: Good time to reach out: Kids range")

    def test_with_identity_confirmed_they_are_stored_once_and_accepted_as_follow_ups(self) -> None:
        self.confirm()
        self.event("Kids range", days_ago=3)
        self.event("Ambiente", "TRADE_FAIR", days_ago=None)
        self.research(self.trigger_field, "Opening stores")
        stored = SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual(sorted(item.suggestion.suggestion_type for item in stored), ["APPROACH", "TIMING", "TIMING"])
        self.assertEqual({item.suggestion.verification_status for item in stored}, {"INFERRED"})
        SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        self.assertEqual(ActionSuggestion.objects.count(), 3)
        timing = ActionSuggestion.objects.get(title="Good time to reach out: Kids range")
        self.assertEqual(timing.suggested_window, "Next 30 days")
        for suggestion in ActionSuggestion.objects.all():
            _, action = ActionSuggestion.accept(suggestion.pk, self.manager)
            self.assertEqual(action.action_type, "FOLLOW_UP")
