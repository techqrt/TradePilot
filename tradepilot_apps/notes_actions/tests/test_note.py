from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.evidence.models import EvidenceClaim, ProfileField
from tradepilot_apps.evidence.tests.factories import link, make_claim, make_verified_claim
from tradepilot_apps.notes_actions.models import Action, Note
from tradepilot_apps.notes_actions.tests.base import NotesActionsTestCase


class NoteTests(NotesActionsTestCase):
    def make(self, **fields) -> Note:
        return Note.create(**{"company_id": self.company.pk, "content": "Asked for a catalogue", "created_by_id": self.sales.pk, **fields})

    def test_a_typed_note_is_user_provided_and_internal(self) -> None:
        claims_before = EvidenceClaim.objects.count()
        note = self.make()
        self.assertEqual((note.verification_status, note.note_type, note.is_active), ("USER_PROVIDED", "GENERAL", True))
        self.assertEqual(note.created_by, self.sales)
        self.assertEqual((EvidenceClaim.objects.count(), ProfileField.objects.count()), (claims_before, 0))  # never a claim

    def test_the_body_is_trimmed_never_empty_and_never_in_the_text_form(self) -> None:
        self.assertEqual(self.make(content="  hello  ").content, "hello")
        for blank in ("", "   "):
            with self.subTest(blank=blank), self.assertRaises(BusinessRuleError):
                self.make(content=blank)
        self.assertNotIn("catalogue", str(self.make()))

    def test_the_database_refuses_an_empty_body(self) -> None:
        note = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Note.objects.filter(pk=note.pk).update(content="")

    def test_note_types_are_restricted(self) -> None:
        with self.assertRaises(ValidationError):
            Note(company=self.company, content="x", note_type="GOSSIP", created_by=self.sales).full_clean()
        for kind in ("REQUIREMENT", "OBJECTION", "SAMPLE_FEEDBACK"):
            self.assertEqual(self.make(note_type=kind).note_type, kind)

    def test_everything_a_note_points_at_belongs_to_the_same_company(self) -> None:
        foreign_action = Action.create(self.other_company.pk, "Call", "CALL", self.sales.pk)
        foreign_claim = make_claim(self.other_company, self.status_field, "x")
        foreign_note = Note.create(self.other_company.pk, "elsewhere", self.sales.pk)
        for related in ({"contact_id": self.other_contact.pk}, {"action_id": foreign_action.pk},
                        {"about_claim_id": foreign_claim.pk}, {"parent_note_id": foreign_note.pk}):
            with self.subTest(related=related), self.assertRaises(BusinessRuleError):
                self.make(**related)
        own_action = Action.create(self.company.pk, "Call", "CALL", self.sales.pk)
        claim = make_claim(self.company, self.status_field, "x")
        note = self.make(contact_id=self.contact.pk, action_id=own_action.pk, about_claim_id=claim.pk)
        self.assertEqual((note.contact, note.action, note.about_claim), (self.contact, own_action, claim))

    def test_replies_go_one_level_deep(self) -> None:
        root = self.make()
        reply = self.make(parent_note_id=root.pk, content="Following up")
        self.assertEqual(list(root.replies.all()), [reply])
        with self.assertRaises(BusinessRuleError):
            self.make(parent_note_id=reply.pk)

    def test_a_note_cannot_be_its_own_parent(self) -> None:
        note = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Note.objects.filter(pk=note.pk).update(parent_note=note)

    def test_clean_reports_the_same_rules_as_form_errors(self) -> None:
        note = Note(company=self.company, content="x", created_by=self.sales, contact=self.other_contact)
        with self.assertRaises(ValidationError):
            note.clean()

    def test_unknown_related_columns_are_refused(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.make(created_at="2020-01-01")

    def test_verified_needs_a_verified_claim_and_conflicting_is_allowed(self) -> None:
        note = self.make()
        note.verification_status = "VERIFIED"
        with self.assertRaises(BusinessRuleError):
            note.save()
        link(note, make_verified_claim(self.company))
        note.save()
        self.assertEqual(Note.objects.get(pk=note.pk).verification_status, "VERIFIED")
        note.verification_status = "CONFLICTING"
        note.save()

    def test_only_the_author_edits_or_removes_a_note(self) -> None:
        note = self.make()
        for person in (self.other_sales, self.manager, self.admin, None):
            with self.subTest(person=getattr(person, "email", None)):
                with self.assertRaises(ForbiddenError):
                    Note.update(note.pk, {"content": "hijacked"}, person)
                with self.assertRaises(ForbiddenError):
                    Note.remove(note.pk, person)
        edited = Note.update(note.pk, {"content": "  Corrected  ", "note_type": "CALL"}, self.sales)
        self.assertEqual((edited.content, edited.note_type), ("Corrected", "CALL"))
        Note.remove(note.pk, self.sales)
        self.assertFalse(Note.objects.get(pk=note.pk).is_active)
        self.assertIsNone(Note.get(note.pk, ["note_id"]))
        with self.assertRaises(NotFoundError):
            Note.update(note.pk, {"content": "again"}, self.sales)

    def test_an_inactive_author_can_no_longer_edit(self) -> None:
        note = self.make()
        self.sales.is_active = False
        with self.assertRaises(ForbiddenError):
            Note.update(note.pk, {"content": "x"}, self.sales)

    def test_who_wrote_it_and_where_it_belongs_cannot_be_changed(self) -> None:
        note = self.make()
        for column in ("company_id", "created_by_id", "parent_note_id", "is_active"):
            with self.subTest(column=column), self.assertRaises(ValidationErrors):
                Note.update(note.pk, {column: 1}, self.sales)

    def test_the_status_can_change_but_verified_still_needs_a_verified_claim(self) -> None:
        note = self.make()
        self.assertEqual(Note.update(note.pk, {"verification_status": "CONFLICTING"}, self.sales).verification_status, "CONFLICTING")
        with self.assertRaises(BusinessRuleError):
            Note.update(note.pk, {"verification_status": "VERIFIED"}, self.sales)
        self.assertEqual(Note.objects.get(pk=note.pk).verification_status, "CONFLICTING")

    def test_contact_and_action_can_be_cleared_but_the_body_cannot(self) -> None:
        note = self.make(contact_id=self.contact.pk)
        self.assertIsNone(Note.update(note.pk, {"contact_id": None}, self.sales).contact)
        with self.assertRaises(ValidationErrors):
            Note.update(note.pk, {"content": None}, self.sales)
