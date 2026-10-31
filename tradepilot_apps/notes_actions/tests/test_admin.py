from django.urls import reverse

from tradepilot_apps.notes_actions.models import Action, Note
from tradepilot_apps.notes_actions.tests.base import NotesActionsTestCase
from tradepilot_apps.notes_actions.tests.test_action import make_suggestion


class NotesActionsAdminTests(NotesActionsTestCase):
    def test_everything_is_read_only(self) -> None:
        note = Note.create(self.company.pk, "Private body text", self.sales.pk)
        action = Action.create(self.company.pk, "Call", "CALL", self.sales.pk)
        suggestion = make_suggestion(self.company, "k")
        self.client.force_login(self.admin)
        for model, row in (("note", note), ("action", action), ("actionsuggestion", suggestion)):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:notes_actions_{model}_changelist")).status_code, 200)
                self.assertEqual(self.client.get(reverse(f"admin:notes_actions_{model}_add")).status_code, 403)
                self.assertEqual(self.client.get(reverse(f"admin:notes_actions_{model}_delete", args=[row.pk])).status_code, 403)
                self.client.post(reverse(f"admin:notes_actions_{model}_change", args=[row.pk]), {"content": "x", "title": "x"})

    def test_the_list_never_shows_a_note_body(self) -> None:
        Note.create(self.company.pk, "Private body text", self.sales.pk)
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(reverse("admin:notes_actions_note_changelist")), "Private body text")

    def test_nothing_was_changed_by_the_admin_forms(self) -> None:
        note = Note.create(self.company.pk, "Original", self.sales.pk)
        self.client.force_login(self.admin)
        self.client.post(reverse("admin:notes_actions_note_change", args=[note.pk]), {"content": "Changed"})
        self.assertEqual(Note.objects.get(pk=note.pk).content, "Original")
