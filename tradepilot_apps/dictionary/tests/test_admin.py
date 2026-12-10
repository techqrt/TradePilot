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

    def retire(self, user, *rows) -> None:
        self.client.force_login(user)
        self.client.post(reverse("admin:dictionary_fielddefinition_changelist"),
                         {"action": "retire_selected", "_selected_action": [row.pk for row in rows]}, follow=True)

    def test_an_admin_can_retire_approved_rows_and_a_draft_is_left_alone(self) -> None:
        FieldDefinition.approve(self.status_field.pk, self.admin)
        draft = FieldDefinition.objects.create(field_key="company.other_draft", label="x", module="COMPANY_PROFILE", data_type="TEXT",
                                               cardinality="ONE", owner_type="RESEARCH", allow_user_entry=True)
        self.retire(self.admin, self.status_field, draft)
        self.assertEqual(FieldDefinition.objects.get(pk=self.status_field.pk).dictionary_status, "DEPRECATED")
        self.assertEqual(FieldDefinition.objects.get(pk=draft.pk).dictionary_status, "DRAFT")
        self.assertIsNone(FieldDefinition.get_live(self.status_field.field_key))

    def test_only_an_admin_can_retire(self) -> None:
        FieldDefinition.approve(self.status_field.pk, self.admin)
        for user in (self.sales, self.manager):
            self.retire(user, self.status_field)
        self.assertEqual(FieldDefinition.objects.get(pk=self.status_field.pk).dictionary_status, "APPROVED")
