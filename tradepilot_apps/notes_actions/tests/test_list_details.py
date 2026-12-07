from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from tradepilot_apps.notes_actions.models import Action, Note
from tradepilot_apps.notes_actions.tests.test_action_api import ActionApiTestCase, noon
from tradepilot_apps.notes_actions.tests.test_timeline import TimelineTestCase, at

LIST = "notes-action-get-all"


class FollowUpSearchTests(ActionApiTestCase):
    def found(self, term: str) -> list[str]:
        response = self.get(LIST, search_key=term)
        self.assertEqual(response.status_code, 200, response.content)
        return self.titles(response)

    def test_the_search_covers_title_subject_message_contact_and_company(self) -> None:
        self.make("Chase the quote", subject="Spring range", message="Mention the zebra pattern", contact_id=self.contact.pk)
        self.make("Other thing", company=self.other_company)
        self.assertEqual(self.found("chase"), ["Chase the quote"])
        self.assertEqual(self.found("spring"), ["Chase the quote"])
        self.assertEqual(self.found("ZEBRA"), ["Chase the quote"])
        self.assertEqual(self.found("pat ex"), ["Chase the quote"])
        self.assertEqual(self.found(self.company.display_name), ["Chase the quote"])
        self.assertEqual(self.found("Other Co"), ["Other thing"])
        self.assertEqual(self.found("nothing matches this"), [])

    def test_the_search_also_applies_to_the_count(self) -> None:
        self.make("Chase", message="needle")
        self.make("Else")
        response = self.get("notes-action-count", search_key="needle")
        self.assertEqual(response.json()["data"]["total"], 1)

    def test_a_contact_with_several_matches_still_lists_each_action_once(self) -> None:
        self.make("Pat one", contact_id=self.contact.pk, message="Pat")
        self.assertEqual(self.found("pat"), ["Pat one"])


class UndatedLastTests(ActionApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.make("Draft with no date")
        self.make("Later", status="OPEN", due_at=noon(9))
        self.make("Sooner", status="OPEN", due_at=noon(2))

    def order(self, **query) -> list[str]:
        return self.titles(self.get(LIST, **query))

    def test_sorting_by_due_time_puts_undated_follow_ups_last_in_both_directions(self) -> None:
        self.assertEqual(self.order(sort_by="dueAt"), ["Sooner", "Later", "Draft with no date"])
        self.assertEqual(self.order(sort_by="dueAt", sort_order="desc"), ["Later", "Sooner", "Draft with no date"])

    def test_other_sorts_are_untouched(self) -> None:
        self.assertEqual(self.order(sort_by="title"), ["Draft with no date", "Later", "Sooner"])
        self.assertEqual(self.order(sort_by="title", sort_order="desc"), ["Sooner", "Later", "Draft with no date"])


class TimelineDetailTests(TimelineTestCase):
    def test_every_item_says_when_it_was_last_changed(self) -> None:
        self.note(at(1))
        self.action(at(2))
        self.decision(at(3), "DISMISSED")
        for item in self.items(self.timeline()):
            self.assertIsNotNone(item["updatedAt"], item["kind"])

    def test_an_edited_note_shows_a_later_update_time(self) -> None:
        note = self.note(at(1), "first")
        before = self.items(self.timeline())[0]
        Note.update(note.pk, {"content": "second"}, self.user)
        after = self.items(self.timeline())[0]
        self.assertGreater(after["updatedAt"], before["updatedAt"])
        self.assertEqual(after["occurredAt"], before["occurredAt"])

    def test_a_note_counts_its_active_replies_and_other_kinds_have_none(self) -> None:
        parent = self.note(at(1), "question")
        first = self.note(at(2), "answer", parent_note_id=parent.pk)
        self.note(at(3), "another", parent_note_id=parent.pk)
        Note.remove(first.pk, self.user)
        self.action(at(4))
        by_content = {item["content"]: item for item in self.items(self.timeline()) if item["kind"] == "NOTE"}
        self.assertEqual((by_content["question"]["replyCount"], by_content["another"]["replyCount"]), (1, 0))
        self.assertTrue(all(item["replyCount"] is None for item in self.items(self.timeline()) if item["kind"] != "NOTE"))

    def test_the_reply_count_is_not_multiplied_by_several_replies_or_claims(self) -> None:
        parent = self.note(at(1), "question")
        for index in range(3):
            self.note(at(2 + index), f"answer {index}", parent_note_id=parent.pk)
        top = next(item for item in self.items(self.timeline()) if item["content"] == "question")
        self.assertEqual(top["replyCount"], 3)

    def test_paging_still_costs_a_constant_number_of_queries(self) -> None:
        def count() -> int:
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.timeline(limit=5).status_code, 200)
            return len(queries)

        self.note(at(1))
        before = count()
        for index in range(8):
            parent = self.note(at(2 + index), f"n{index}")
            self.note(at(20 + index), f"r{index}", parent_note_id=parent.pk)
        self.assertEqual(count(), before)
