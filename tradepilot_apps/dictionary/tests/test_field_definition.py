import time

from django.db import IntegrityError, transaction

from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.dictionary.models import DictionaryStatus, FieldDefinition, OwnerType
from tradepilot_apps.evidence.tests.base import PASSWORD, EvidenceTestCase
from tradepilot_apps.evidence.tests.factories import make_definition


class FieldDefinitionConstraintTests(EvidenceTestCase):
    def test_defaults_describe_a_draft_researched_field(self) -> None:
        definition = make_definition("company.example", allow_user_entry=False)
        self.assertEqual((definition.dictionary_status, definition.version, definition.min_source_categories), ("DRAFT", 1, 1))
        self.assertIsNone(definition.required_confidence)
        self.assertFalse(definition.is_required_for_stop)
        self.assertIsNone(definition.approved_by)
        self.assertIsNotNone(definition.created_at)
        self.assertIn("company.example v1", str(definition))

    def test_a_key_and_version_pair_is_unique(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            FieldDefinition.objects.create(field_key="company.status", version=1, label="x", module="COMPANY_PROFILE",
                                           data_type="TEXT", owner_type="RESEARCH", dictionary_status="DEPRECATED")

    def test_only_one_draft_per_key(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            FieldDefinition.objects.create(field_key="company.status", version=2, label="x", module="COMPANY_PROFILE",
                                           data_type="TEXT", owner_type="RESEARCH")

    def test_thresholds_are_bounded(self) -> None:
        for column, bad in (("required_confidence", 101), ("min_source_categories", 0), ("version", 0)):
            with self.subTest(column=column), self.assertRaises(IntegrityError), transaction.atomic():
                FieldDefinition.objects.filter(pk=self.status_field.pk).update(**{column: bad})

    def test_a_derived_or_system_field_cannot_accept_user_entry(self) -> None:
        for owner in (OwnerType.DERIVED, OwnerType.SYSTEM):
            with self.subTest(owner=owner), self.assertRaises(IntegrityError), transaction.atomic():
                make_definition(f"internal.bad_{owner.lower()}", owner_type=owner, allow_user_entry=True)

    def test_an_approved_enum_needs_its_values(self) -> None:
        enum_field = make_definition("company.kind", data_type="ENUM", enum_values=None)  # a draft may be incomplete
        with self.assertRaises(IntegrityError), transaction.atomic():
            FieldDefinition.objects.filter(pk=enum_field.pk).update(
                dictionary_status="APPROVED", approved_by=self.admin, approved_at="2026-01-01T00:00:00Z"
            )

    def test_approved_means_approved_by_a_person(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            FieldDefinition.objects.filter(pk=self.status_field.pk).update(dictionary_status="APPROVED")


class ApprovalAndVersionTests(EvidenceTestCase):
    def test_only_an_admin_can_approve(self) -> None:
        for person in (self.sales, None):
            with self.subTest(person=person), self.assertRaises(ForbiddenError):
                FieldDefinition.approve(self.status_field.pk, person)
        inactive = User.objects.create_user("gone@example.com", PASSWORD, name="Gone", role=UserRole.ADMIN, is_active=False)
        with self.assertRaises(ForbiddenError):
            FieldDefinition.approve(self.status_field.pk, inactive)
        self.assertEqual(FieldDefinition.objects.get(pk=self.status_field.pk).dictionary_status, "DRAFT")

    def test_approving_records_who_and_when(self) -> None:
        approved = FieldDefinition.approve(self.status_field.pk, self.admin)
        self.assertEqual(approved.dictionary_status, DictionaryStatus.APPROVED)
        self.assertEqual(approved.approved_by, self.admin)
        self.assertIsNotNone(approved.approved_at)

    def test_only_a_draft_can_be_approved_and_a_missing_field_is_not_found(self) -> None:
        FieldDefinition.approve(self.status_field.pk, self.admin)
        with self.assertRaises(BusinessRuleError):
            FieldDefinition.approve(self.status_field.pk, self.admin)
        with self.assertRaises(NotFoundError):
            FieldDefinition.approve(99999, self.admin)

    def test_an_approved_row_is_never_edited_in_place(self) -> None:
        approved = FieldDefinition.approve(self.status_field.pk, self.admin)
        for column, value in (("label", "Changed"), ("min_source_categories", 2), ("owner_type", "SALES"), ("sort_order", 9),
                              ("enum_values", ["A"]), ("field_key", "company.renamed"), ("required_confidence", 90)):
            with self.subTest(column=column):
                setattr(approved, column, value)
                with self.assertRaises(BusinessRuleError):
                    approved.save()
                approved.refresh_from_db()

    def test_an_approved_row_can_only_move_to_deprecated(self) -> None:
        approved = FieldDefinition.approve(self.status_field.pk, self.admin)
        approved.dictionary_status = "DRAFT"
        with self.assertRaises(BusinessRuleError):
            approved.save()
        approved.refresh_from_db()
        approved.dictionary_status = "DEPRECATED"
        approved.save()

    def test_a_draft_row_can_still_be_edited(self) -> None:
        self.status_field.label = "Edited"
        self.status_field.save()
        self.assertEqual(FieldDefinition.objects.get(pk=self.status_field.pk).label, "Edited")

    def test_a_change_to_an_approved_field_is_a_new_draft_version_beside_it(self) -> None:
        FieldDefinition.approve(self.status_field.pk, self.admin)
        draft = FieldDefinition.new_draft_version("company.status", {"label": "Status v2", "min_source_categories": 2})
        self.assertEqual((draft.version, draft.dictionary_status, draft.label, draft.min_source_categories), (2, "DRAFT", "Status v2", 2))
        self.assertIsNone(draft.approved_by)
        self.assertEqual(FieldDefinition.get_live("company.status").version, 1)  # the approved one keeps serving

    def test_new_version_rules(self) -> None:
        with self.assertRaises(BusinessRuleError):  # a DRAFT is edited, not versioned
            FieldDefinition.new_draft_version("company.status", {})
        FieldDefinition.approve(self.status_field.pk, self.admin)
        FieldDefinition.new_draft_version("company.status", {"label": "v2"})
        with self.assertRaises(BusinessRuleError):  # one draft at a time
            FieldDefinition.new_draft_version("company.status", {})
        with self.assertRaises(NotFoundError):
            FieldDefinition.new_draft_version("nope.nothing", {})

    def test_a_new_version_cannot_change_the_key_or_the_approver(self) -> None:
        FieldDefinition.approve(self.status_field.pk, self.admin)
        for column in ("field_key", "approved_by_id", "version", "dictionary_status"):
            with self.subTest(column=column), self.assertRaises(BusinessRuleError):
                FieldDefinition.new_draft_version("company.status", {column: "x"})

    def test_approving_the_new_version_deprecates_the_old_one(self) -> None:
        first = FieldDefinition.approve(self.status_field.pk, self.admin)
        second = FieldDefinition.new_draft_version("company.status", {"label": "v2"})
        FieldDefinition.approve(second.pk, self.admin)
        first.refresh_from_db()
        self.assertEqual(first.dictionary_status, DictionaryStatus.DEPRECATED)
        live = FieldDefinition.get_live("company.status")
        self.assertEqual((live.version, live.dictionary_status), (2, "APPROVED"))
        self.assertEqual(FieldDefinition.objects.filter(field_key="company.status").count(), 2)


class FieldDefinitionLookupTests(EvidenceTestCase):
    def test_live_prefers_approved_then_draft(self) -> None:
        self.assertEqual(FieldDefinition.get_live("company.status").dictionary_status, "DRAFT")
        FieldDefinition.approve(self.status_field.pk, self.admin)
        FieldDefinition.new_draft_version("company.status", {"label": "v2"})
        self.assertEqual(FieldDefinition.get_live("company.status").dictionary_status, "APPROVED")
        self.assertIsNone(FieldDefinition.get_live("nope.nothing"))

    def test_get_and_get_all_are_whitelisted(self) -> None:
        self.assertEqual(FieldDefinition.get(self.status_field.pk, ["field_key"]), {"field_key": "company.status"})
        keys = [r["field_key"] for r in FieldDefinition.get_all(["field_key"], filter_key="owner_type", filter_value="SALES")]
        self.assertEqual(keys, ["internal.opportunity_stage", "internal.sales_owner"])
        self.assertEqual([r["field_key"] for r in FieldDefinition.get_all(["field_key"], search_key="BUSINESS")], ["company.business_model"])
        for bad in ("label", "approved_by_id", "description"):
            with self.subTest(key=bad), self.assertRaises(ValidationErrors):
                FieldDefinition.get_all(["field_key"], filter_key=bad, filter_value="x")
        with self.assertRaises(ValidationErrors):
            FieldDefinition.get_all(["field_key"], ordering="password")

    def test_updated_at_moves_when_a_draft_changes(self) -> None:
        before = self.status_field.updated_at
        time.sleep(0.01)
        self.status_field.description = "Now described"
        self.status_field.save()
        self.assertGreater(FieldDefinition.objects.get(pk=self.status_field.pk).updated_at, before)

