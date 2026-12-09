from django.conf import settings
from django.core.exceptions import ValidationError
from datetime import datetime

from django.db import models, transaction
from django.db.models import Count, F, Q

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.common.model_helpers import (
    apply_fields,
    assert_unchanged,
    validated_filter,
    validated_named_filters,
    validated_ordering,
)
from tradepilot_apps.common.models import ComplianceStatus, EvidenceBackedModel, SoftDeleteModel, TimestampedModel, VerificationStatus
from tradepilot_apps.evidence.models import EvidenceClaim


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
    UPDATABLE = {"content", "note_type", "contact_id", "action_id", "about_claim_id", "verification_status"}
    FILTERABLE = {"company_id", "note_type", "verification_status", "contact_id", "action_id", "about_claim_id",
                  "parent_note_id", "created_by_id"}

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
    def create(
        company_id: int, content: str, created_by_id: int, note_type: str = NoteType.GENERAL, *,
        evidence_claim_ids: list[int] | None = None, verification_status: str | None = None, **related,
    ) -> "Note":
        """`related` may hold contact_id, action_id, about_claim_id and parent_note_id. `evidence_claim_ids` are the
        claims the note relies on; `verification_status` can only be VERIFIED when one of them is VERIFIED."""
        unknown = set(related) - {"contact_id", "action_id", "about_claim_id", "parent_note_id"}
        if unknown:
            raise BusinessRuleError(f"Unknown note field: {sorted(unknown)[0]}")
        Note._check_related_exist(related)
        with transaction.atomic():
            note = Note(company_id=company_id, content=content, created_by_id=created_by_id, note_type=note_type, **related)
            note.save()
            Note._link_claims(note, evidence_claim_ids)
            if verification_status and verification_status != note.verification_status:
                note.verification_status = verification_status
                note.save()  # the guard now sees the linked claims
        return note

    @staticmethod
    def update(note_id: int, fields: dict, actor, *, evidence_claim_ids: list[int] | None = None, expected_updated_at=None) -> "Note":
        """Only the author changes a note. A key set to None clears that column (where it may be empty).
        `evidence_claim_ids`, when given, replaces the linked claims (an empty list unlinks them all)."""
        note = Note._get_active(note_id)
        Note._assert_author(note, actor)
        Note._check_related_exist(fields)
        with transaction.atomic():
            assert_unchanged(note, expected_updated_at)
            apply_fields(note, fields, Note.UPDATABLE)
            Note._link_claims(note, evidence_claim_ids)
            note.save()  # re-checks the relations and that VERIFIED still has a VERIFIED claim behind it
        return note

    @staticmethod
    def remove(note_id: int, actor) -> None:
        """Soft delete. A note that still has replies stays: their authors are other people and only they can remove them."""
        note = Note._get_active(note_id)
        Note._assert_author(note, actor)
        if note.replies.filter(is_active=True).exists():
            raise BusinessRuleError("This note has replies; remove them first")
        note.is_active = False
        note.save()

    @staticmethod
    def get(note_id: int, values: list[str]) -> dict | None:
        return Note._visible().filter(note_id=note_id).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        named_filters: dict | None = None,
        top_level_only: bool = False,
    ) -> list[dict]:
        """Active notes of active companies. Conflicting notes are never hidden; filter on `verification_status` to find them."""
        filters = validated_filter(filter_key, filter_value, Note.FILTERABLE, Note)
        filters.update(validated_named_filters(named_filters, Note.FILTERABLE))
        notes = Note._visible().filter(**filters)
        if top_level_only:
            notes = notes.filter(parent_note__isnull=True)
        if from_date:
            notes = notes.filter(created_at__gte=from_date)
        if to_date:
            notes = notes.filter(created_at__lte=to_date)
        if search_key.strip():
            notes = notes.filter(content__icontains=search_key.strip())
        return list(notes.order_by(*validated_ordering(Note, ordering)).values(*values))

    @staticmethod
    def claim_ids(note_id: int) -> list[int]:
        """Ids of the linked claims the claim list shows (a claim whose source became RESTRICTED is not named)."""
        return list(Note.evidence_claims.through.objects.filter(note_id=note_id)
                    .exclude(evidenceclaim__source__compliance_status=ComplianceStatus.RESTRICTED)
                    .order_by("evidenceclaim_id").values_list("evidenceclaim_id", flat=True))

    @staticmethod
    def _visible():
        """Active notes of active companies, with `reply_count` and `evidence_claim_count` on every row."""
        return Note.objects.filter(is_active=True, company__is_active=True).annotate(
            reply_count=Count("replies", filter=Q(replies__is_active=True), distinct=True),
            evidence_claim_count=Count("evidence_claims", filter=~Q(evidence_claims__source__compliance_status=ComplianceStatus.RESTRICTED),
                                       distinct=True),
        )

    @staticmethod
    def _link_claims(note: "Note", claim_ids: list[int] | None) -> None:
        """Links the claims a note relies on. They must be visible to the author and belong to the note's company.
        Linking never changes a claim."""
        if claim_ids is None:
            return
        wanted = list(dict.fromkeys(claim_ids))
        Note._check_claims_visible(wanted, "evidence_claim_ids")
        claims = list(EvidenceClaim.visible(include_restricted=False).filter(pk__in=wanted))
        if any(claim.company_id != note.company_id for claim in claims):
            raise BusinessRuleError("The claims must belong to the same company as the note")
        note.evidence_claims.set(claims)

    @staticmethod
    def _check_claims_visible(claim_ids: list[int], field: str) -> None:
        found = set(EvidenceClaim.visible(include_restricted=False).filter(pk__in=claim_ids).values_list("pk", flat=True))
        if set(claim_ids) - found:
            raise ValidationErrors([{field: ["No claim with this id is available"]}])

    @staticmethod
    def _check_related_exist(related: dict) -> None:
        """What a note points at must exist and be active; a wrong id is a field error, not a server error."""
        from tradepilot_apps.companies.models import Contact

        problems = []
        checks = (("contact_id", lambda pk: Contact.get(pk, ["company_id"]), "contact"),
                  ("parent_note_id", lambda pk: Note.get(pk, ["company_id"]), "note"))
        for field, lookup, label in checks:
            if related.get(field) is not None and lookup(related[field]) is None:
                problems.append({field: [f"No active {label} has this id"]})
        if related.get("action_id") is not None:
            from tradepilot_apps.notes_actions.models.action import Action

            if Action.get(related["action_id"], ["company_id"]) is None:
                problems.append({"action_id": ["No active action has this id"]})
        if problems:
            raise ValidationErrors(problems)
        if related.get("about_claim_id") is not None:
            Note._check_claims_visible([related["about_claim_id"]], "about_claim_id")

    @staticmethod
    def _assert_author(note: "Note", actor) -> None:
        if not (actor and actor.is_active and actor.pk == note.created_by_id):
            raise ForbiddenError("Only the author can change a note")

    @staticmethod
    def _get_active(note_id: int) -> "Note":
        note = Note.objects.filter(note_id=note_id, is_active=True, company__is_active=True).first()
        if note is None:
            raise NotFoundError("Note not found")
        return note
