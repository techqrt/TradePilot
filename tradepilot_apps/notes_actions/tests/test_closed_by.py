from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from tradepilot_apps.accounts.models import User, UserRole

from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.notes_actions.tests.test_action_api import ActionApiTestCase, noon
from tradepilot_apps.notes_actions.tests.test_timeline import TimelineTestCase, at


class WhoClosedItTests(ActionApiTestCase):
    def row(self, action: Action) -> dict:
        return self.get("notes-action-get", action_id=action.pk).json()["data"]

    def open_action(self, **fields) -> Action:
        return self.make("Chase", status="OPEN", assigned_to_id=self.other_sales.pk, **fields)

    def test_the_person_who_finishes_it_is_recorded_not_the_creator_or_assignee(self) -> None:
        action = self.open_action()  # created by sales, assigned to other sales
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.move(action.pk, "DONE", outcome="INTERESTED").status_code, 200)
        row = self.row(action)
        self.assertEqual((row["closedById"], row["closedByName"], row["createdByName"], row["assignedToName"]),
                         (self.manager.pk, "Manager", "Example Sales", "Other Sales"))

    def test_the_person_who_cancels_it_is_recorded(self) -> None:
        action = self.make("Draft idea")
        self.assertEqual(self.move(action.pk, "CANCELLED").status_code, 200)
        self.assertEqual(self.row(action)["closedById"], self.user.pk)

    def test_open_draft_and_in_progress_actions_have_nobody(self) -> None:
        draft, started = self.make("Draft"), self.open_action()
        self.assertEqual(self.move(started.pk, "IN_PROGRESS").status_code, 200)
        for action in (draft, started):
            row = self.row(action)
            self.assertEqual((row["closedById"], row["closedByName"]), (None, None))

    def test_reopening_forgets_who_closed_it_and_closing_again_names_the_new_person(self) -> None:
        action = self.open_action()
        self.move(action.pk, "DONE", outcome="INTERESTED")
        self.assertEqual(self.row(action)["closedById"], self.user.pk)
        self.sign_in_as("admin@example.com")
        self.assertEqual(self.move(action.pk, "OPEN", outcome_note="Customer called back").status_code, 200)
        self.assertEqual(self.row(action)["closedById"], None)
        self.move(action.pk, "CANCELLED")
        self.assertEqual((self.row(action)["closedById"], self.row(action)["closedByName"]), (self.admin.pk, "Admin"))

    def test_logging_an_activity_records_the_person_who_logged_it(self) -> None:
        response = self.post("notes-action-create", {"company_id": self.company.pk, "action_type": "CALL", "status": "DONE", "outcome": "INTERESTED"})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["data"]["closedById"], self.user.pk)

    def test_creating_and_editing_do_not_set_it_and_it_cannot_be_sent(self) -> None:
        response = self.add(closed_by_id=self.admin.pk)
        action_id = response.json()["data"]["actionId"]
        self.assertEqual(response.json()["data"]["closedById"], None)
        self.edit(action_id, title="Renamed", closed_by_id=self.admin.pk)
        self.assertEqual(Action.objects.get(pk=action_id).closed_by_id, None)

    def test_the_list_and_the_selected_columns_carry_it(self) -> None:
        action = self.open_action()
        self.move(action.pk, "DONE", outcome="INTERESTED")
        listed = self.get("notes-action-get-all", values="actionId,closedByName").json()["data"]["data"]
        self.assertEqual(listed, [{"actionId": action.pk, "closedByName": "Example Sales"}])

    def test_actions_closed_before_this_was_recorded_show_null(self) -> None:
        action = self.open_action()
        self.move(action.pk, "DONE", outcome="INTERESTED")
        Action.objects.filter(pk=action.pk).update(closed_by=None)
        row = self.row(action)
        self.assertEqual((row["status"], row["closedById"], row["closedByName"]), ("DONE", None, None))

    def test_the_database_refuses_a_closer_on_an_action_that_is_not_closed(self) -> None:
        action = self.open_action()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Action.objects.filter(pk=action.pk).update(closed_by=self.user)
        draft = self.make("Draft")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Action.objects.filter(pk=draft.pk).update(closed_by=self.user)

    def test_the_database_allows_a_closer_on_done_and_cancelled(self) -> None:
        action = self.open_action()
        self.move(action.pk, "DONE", outcome="INTERESTED")
        Action.objects.filter(pk=action.pk).update(closed_by=self.admin)
        Action.objects.filter(pk=action.pk).update(status="CANCELLED", completed_at=None, outcome=None)
        self.assertEqual(Action.objects.get(pk=action.pk).closed_by_id, self.admin.pk)

    def test_a_person_who_only_closed_an_action_cannot_be_deleted(self) -> None:
        closer = User.objects.create_user("closer@example.com", "correct-horse-battery-9", name="Closer", role=UserRole.MANAGER)
        action = self.open_action()  # created by sales, assigned to other sales: the closer has no other link to it
        Action.transition(action.pk, "DONE", closer, outcome="INTERESTED")
        with self.assertRaises(ProtectedError):
            closer.delete()
        self.assertEqual(Action.objects.get(pk=action.pk).closed_by_id, closer.pk)


class TimelineWhoClosedItTests(TimelineTestCase):
    def test_an_action_item_names_who_closed_it_and_other_kinds_have_none(self) -> None:
        self.action(at(1), "Called")
        self.note(at(2))
        items = {item["kind"]: item for item in self.items(self.timeline())}
        self.assertEqual(items["ACTION"]["closedByName"], "Example Sales")
        self.assertIsNone(items["NOTE"]["closedByName"])

    def test_an_open_action_has_nobody_and_the_actor_stays_the_creator(self) -> None:
        self.action(at(1), "Planned", done=False)
        item = self.items(self.timeline())[0]
        self.assertEqual((item["closedByName"], item["actorName"]), (None, "Example Sales"))
