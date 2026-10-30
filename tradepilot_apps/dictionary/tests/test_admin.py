from django.urls import reverse

from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.tests.base import EvidenceTestCase


class DictionaryAdminTests(EvidenceTestCase):
    def test_an_admin_can_approve_selected_drafts(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("admin:dictionary_fielddefinition_changelist"),
            {"action": "approve_selected", "_selected_action": [self.status_field.pk]}, follow=True,
        )
        self.assertContains(response, "1 row(s) approved.")
        approved = FieldDefinition.objects.get(pk=self.status_field.pk)
        self.assertEqual((approved.dictionary_status, approved.approved_by), ("APPROVED", self.admin))

    def test_a_non_admin_cannot_reach_the_dictionary_admin(self) -> None:
        self.client.force_login(self.sales)
        self.client.post(
            reverse("admin:dictionary_fielddefinition_changelist"),
            {"action": "approve_selected", "_selected_action": [self.status_field.pk]},
        )
        self.assertEqual(FieldDefinition.objects.get(pk=self.status_field.pk).dictionary_status, "DRAFT")

    def test_an_approved_row_is_shown_read_only(self) -> None:
        FieldDefinition.approve(self.status_field.pk, self.admin)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("admin:dictionary_fielddefinition_change", args=[self.status_field.pk])).content.decode()
        self.assertNotIn('name="label"', page)

    def test_a_draft_row_is_editable_and_nothing_can_be_deleted(self) -> None:
        self.client.force_login(self.admin)
        page = self.client.get(reverse("admin:dictionary_fielddefinition_change", args=[self.status_field.pk])).content.decode()
        self.assertIn('name="label"', page)
        self.assertEqual(self.client.get(reverse("admin:dictionary_fielddefinition_delete", args=[self.status_field.pk])).status_code, 403)
