from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.model_helpers import apply_fields
from tradepilot_apps.common.models import EvidenceBackedModel, SoftDeleteModel, TimestampedModel, VerificationStatus


class NoteType(models.TextChoices):
    CALL = "CALL"
    MEETING = "MEETING"
    EMAIL = "EMAIL"
    WHATSAPP = "WHATSAPP"
    REQUIREMENT = "REQUIREMENT"
    OBJECTION = "OBJECTION"
    SAMPLE_FEEDBACK = "SAMPLE_FEEDBACK"
    GENERAL = "GENERAL"


class Note(EvidenceBackedModel, TimestampedModel, SoftDeleteModel):
    """What a person at Tanshu wrote about a company: an internal record, kept apart from public research.
    Writing a note never creates or edits an evidence claim. A note may link claims it relies on, and may
    comment on one claim (`about_claim`), but it is never itself a claim. The body is personal data: it never
    goes into logs or the activity log."""

    verification_status = models.CharField(
        max_length=20, choices=VerificationStatus.choices, default=VerificationStatus.USER_PROVIDED, verbose_name="Verification status"
    )
    note_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="notes", verbose_name="Company")
    contact = models.ForeignKey(
        "companies.Contact", null=True, blank=True, on_delete=models.PROTECT, related_name="notes", verbose_name="Contact"
    )
    action = models.ForeignKey(
        "notes_actions.Action", null=True, blank=True, on_delete=models.PROTECT, related_name="notes", verbose_name="Action"
    )
    about_claim = models.ForeignKey(
        "evidence.EvidenceClaim", null=True, blank=True, on_delete=models.PROTECT, related_name="annotating_notes",
        verbose_name="About claim",
    )
    parent_note = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="replies", verbose_name="Reply to"
    )
    note_type = models.CharField(max_length=20, choices=NoteType.choices, default=NoteType.GENERAL, verbose_name="Note type")
    content = models.TextField(verbose_name="Content")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_notes", editable=False, verbose_name="Created by"
    )

    # Who a note belongs to cannot be moved, and only the author edits it (decision D2).
    UPDATABLE = {"content", "note_type", "contact_id", "action_id", "about_claim_id"}

    class Meta(EvidenceBackedModel.Meta):
        db_table = "note"
        ordering = ["-created_at", "-note_id"]
        indexes = [
            models.Index(fields=["company", "created_at"], name="note_company_created"),
            models.Index(fields=["parent_note"], name="note_parent"),
        ]
        constraints = [
            *EvidenceBackedModel.Meta.constraints,
            models.CheckConstraint(condition=~Q(content=""), name="note_content_not_empty"),
            models.CheckConstraint(
                condition=Q(parent_note__isnull=True) | ~Q(parent_note=F("note_id")), name="note_not_own_parent"
            ),
        ]

    def __str__(self) -> str:
        return f"Note {self.pk} ({self.note_type})"  # never the body

    def save(self, *args, **kwargs) -> None:
        self.content = (self.content or "").strip()
        if not self.content:
            raise BusinessRuleError("A note cannot be empty")
        self.check_relations()
        super().save(*args, **kwargs)

    def check_relations(self) -> None:
        """Everything a note points at belongs to the same company, and replies go one level deep."""
        for name, label in (("contact", "contact"), ("action", "action"), ("about_claim", "claim"), ("parent_note", "parent note")):
            related = getattr(self, name) if getattr(self, f"{name}_id") is not None else None
            if related is not None and related.company_id != self.company_id:
                raise BusinessRuleError(f"The {label} must belong to the same company as the note")
        if self.parent_note_id is not None and self.parent_note.parent_note_id is not None:
            raise BusinessRuleError("Replies go one level deep: reply to the original note instead")

    def clean(self) -> None:
        super().clean()
        try:
            self.check_relations()
        except BusinessRuleError as error:
            raise ValidationError(error.message) from error

    # ---- data access ----

    @staticmethod
    def create(company_id: int, content: str, created_by_id: int, note_type: str = NoteType.GENERAL, **related) -> "Note":
        """`related` may hold contact_id, action_id, about_claim_id and parent_note_id."""
        unknown = set(related) - {"contact_id", "action_id", "about_claim_id", "parent_note_id"}
        if unknown:
            raise BusinessRuleError(f"Unknown note field: {sorted(unknown)[0]}")
        note = Note(company_id=company_id, content=content, created_by_id=created_by_id, note_type=note_type, **related)
        note.save()
        return note

    @staticmethod
    def update(note_id: int, fields: dict, actor) -> "Note":
        """Only the author changes a note. A key set to None clears that column (where it may be empty)."""
        note = Note._get_active(note_id)
        Note._assert_author(note, actor)
        apply_fields(note, fields, Note.UPDATABLE)
        note.save()
        return note

    @staticmethod
    def remove(note_id: int, actor) -> None:
        note = Note._get_active(note_id)
        Note._assert_author(note, actor)
        note.is_active = False
        note.save()

    @staticmethod
    def get(note_id: int, values: list[str]) -> dict | None:
        return Note.objects.filter(note_id=note_id, is_active=True).values(*values).first()

    @staticmethod
    def _assert_author(note: "Note", actor) -> None:
        if not (actor and actor.is_active and actor.pk == note.created_by_id):
            raise ForbiddenError("Only the author can change a note")

    @staticmethod
    def _get_active(note_id: int) -> "Note":
        note = Note.objects.filter(note_id=note_id, is_active=True).first()
        if note is None:
            raise NotFoundError("Note not found")
        return note
