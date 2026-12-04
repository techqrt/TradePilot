from django.conf import settings
from django.db import models
from django.db.models import Q

from datetime import datetime

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.model_helpers import validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import (
    ComplianceStatus,
    EvidenceScope,
    SourceType,
    TimestampedModel,
    VerificationStatus,
)

# After insert only these two links may be set (a later claim supersedes this one, or puts it in a conflict).
MUTABLE_AFTER_INSERT = ("superseded_by_id", "conflict_set_id", "updated_at")
LINK_COLUMNS = ("superseded_by_id", "conflict_set_id")


class EvidenceClaim(TimestampedModel):
    """One observation about one field of one company, with its provenance. Never edited and never deleted:
    a correction is a new claim that supersedes the old one."""

    claim_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="claims", verbose_name="Company")
    field_definition = models.ForeignKey(
        "dictionary.FieldDefinition", on_delete=models.PROTECT, related_name="claims", verbose_name="Field"
    )
    # NULL means a person cleared a sales-owned field; every other claim carries a value.
    value = models.JSONField(null=True, blank=True, verbose_name="Value")
    source_type = models.CharField(max_length=25, choices=SourceType.choices, verbose_name="Source type")
    source = models.ForeignKey(
        "evidence.Source", null=True, blank=True, on_delete=models.PROTECT, related_name="claims", verbose_name="Source"
    )
    intake = models.ForeignKey(
        "intake.IntakeRecord", null=True, blank=True, on_delete=models.PROTECT, related_name="claims", verbose_name="Intake record"
    )
    research_run = models.ForeignKey(
        "research.ResearchRun", null=True, blank=True, on_delete=models.PROTECT, related_name="claims", verbose_name="Research run"
    )
    research_question = models.ForeignKey(
        "research.ResearchQuestion", null=True, blank=True, on_delete=models.PROTECT, related_name="claims",
        verbose_name="Research question",
    )
    supporting_evidence = models.TextField(blank=True, default="", verbose_name="Supporting evidence")
    evidence_scope = models.CharField(max_length=20, choices=EvidenceScope.choices, null=True, blank=True, verbose_name="Evidence scope")
    confidence = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Confidence (0 to 100)")
    last_verified_at = models.DateTimeField(null=True, blank=True, verbose_name="Last verified at")
    verification_status = models.CharField(
        max_length=20, choices=VerificationStatus.choices, default=VerificationStatus.UNVERIFIED, verbose_name="Verification status"
    )
    conflict_set = models.ForeignKey(
        "evidence.ConflictSet", null=True, blank=True, on_delete=models.PROTECT, related_name="claims", verbose_name="Conflict set"
    )
    superseded_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="supersedes", verbose_name="Superseded by"
    )
    is_ai_generated = models.BooleanField(default=False, verbose_name="Is AI generated")
    extracted_by = models.CharField(max_length=255, blank=True, default="", verbose_name="Extracted by")
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="entered_claims",
        verbose_name="Entered by",
    )

    class Meta:
        db_table = "evidence_claim"
        ordering = ["created_at", "claim_id"]
        indexes = [
            models.Index(fields=["company", "field_definition"], name="evidence_claim_company_field"),
            models.Index(fields=["conflict_set"], name="evidence_claim_conflict"),
            models.Index(fields=["source"], name="evidence_claim_source"),
            models.Index(fields=["research_run"], name="evidence_claim_run"),
            models.Index(
                fields=["company", "field_definition"], name="evidence_claim_current",
                condition=Q(superseded_by__isnull=True),
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(confidence__isnull=True) | Q(confidence__lte=100), name="evidence_claim_confidence_range"
            ),
            models.CheckConstraint(
                condition=~Q(verification_status="VERIFIED")
                | (~Q(supporting_evidence="") & Q(last_verified_at__isnull=False) & (Q(source__isnull=False) | Q(source_type="INTERNAL_CRM"))),
                name="evidence_claim_verified_needs_proof",
            ),
            models.CheckConstraint(
                condition=Q(source__isnull=False) | Q(source_type__in=["USER_ENTRY", "INTERNAL_CRM"])
                | Q(verification_status__in=["INFERRED", "UNVERIFIED"]),
                name="evidence_claim_unsourced_status_cap",
            ),
            models.CheckConstraint(condition=~Q(is_ai_generated=True) | ~Q(extracted_by=""), name="evidence_claim_ai_has_extractor"),
            models.CheckConstraint(
                condition=~Q(source_type="USER_ENTRY") | Q(entered_by__isnull=False), name="evidence_claim_user_entry_has_author"
            ),
            models.CheckConstraint(
                condition=Q(value__isnull=False) | Q(source_type="USER_ENTRY"), name="evidence_claim_empty_value_is_a_person_clearing"
            ),
            # Conflict lives on the conflict set and the profile field, never on a single claim (lock L8).
            models.CheckConstraint(condition=~Q(verification_status="CONFLICTING"), name="evidence_claim_never_conflicting"),
            models.CheckConstraint(
                condition=Q(superseded_by__isnull=True) | ~Q(superseded_by=models.F("claim_id")), name="evidence_claim_not_own_successor"
            ),
        ]

    FILTERABLE = {"company_id", "field_definition__field_key", "verification_status", "conflict_set_id", "source_type",
                  "evidence_scope", "is_ai_generated"}

    def __str__(self) -> str:
        return f"Claim {self.pk} ({self.verification_status})"

    # ---- reads: claims of inactive companies are never returned, and claims from a RESTRICTED source are
    # hidden unless the caller says it may see them ----

    @staticmethod
    def visible(include_restricted: bool):
        claims = EvidenceClaim.objects.filter(company__is_active=True)
        if not include_restricted:
            claims = claims.exclude(source__compliance_status=ComplianceStatus.RESTRICTED)
        return claims

    @staticmethod
    def withhold_restricted(rows: list[dict] | dict | None, key: str) -> None:
        """Sets `row[key]` (a claim id) to None where that claim comes from a RESTRICTED source. A read of something
        else that names a claim (a conflict decision, a closed gap) must not name a claim the claim list hides."""
        listed = [rows] if isinstance(rows, dict) else (rows or [])
        named = {row[key] for row in listed if key in row and row[key] is not None}
        if not named:
            return
        hidden = set(EvidenceClaim.objects.filter(pk__in=named, source__compliance_status=ComplianceStatus.RESTRICTED)
                     .values_list("pk", flat=True))
        for row in listed:
            if row.get(key) in hidden:
                row[key] = None

    @staticmethod
    def get(claim_id: int, values: list[str], include_restricted: bool = False) -> dict | None:
        return EvidenceClaim.visible(include_restricted).filter(claim_id=claim_id).values(*values).first()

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
        current_only: bool = False,
        include_restricted: bool = False,
    ) -> list[dict]:
        """`current_only` leaves out claims that a later claim superseded."""
        filters = validated_filter(filter_key, filter_value, EvidenceClaim.FILTERABLE, EvidenceClaim)
        filters.update(validated_named_filters(named_filters, EvidenceClaim.FILTERABLE))
        claims = EvidenceClaim.visible(include_restricted).filter(**filters)
        if current_only:
            claims = claims.filter(superseded_by__isnull=True)
        if from_date:
            claims = claims.filter(created_at__gte=from_date)
        if to_date:
            claims = claims.filter(created_at__lte=to_date)
        if search_key.strip():
            claims = claims.filter(supporting_evidence__icontains=search_key.strip())
        return list(claims.order_by(*validated_ordering(EvidenceClaim, ordering)).values(*values))

    def save(self, *args, **kwargs) -> None:
        if self._state.adding:
            self._check_source_type_matches_source()
            if self.source_type == SourceType.USER_ENTRY and self.verification_status == VerificationStatus.UNVERIFIED:
                self.verification_status = VerificationStatus.USER_PROVIDED
        else:
            self._refuse_to_rewrite_history()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise BusinessRuleError("Evidence claims are never deleted; supersede the claim instead")

    def _check_source_type_matches_source(self) -> None:
        """A database CHECK cannot compare two tables, so the rule lives here (lock L1)."""
        if self.source_id is not None and self.source.source_type != self.source_type:
            raise BusinessRuleError(
                f"The claim's source type ({self.source_type}) must equal its source's type ({self.source.source_type})"
            )

    def _refuse_to_rewrite_history(self) -> None:
        stored = EvidenceClaim.objects.filter(pk=self.pk).values().first()
        if stored is None:
            return
        changed = [
            field.attname for field in self._meta.concrete_fields
            if field.attname not in MUTABLE_AFTER_INSERT and stored[field.attname] != getattr(self, field.attname)
        ]
        already_linked = [
            name for name in LINK_COLUMNS if stored[name] is not None and stored[name] != getattr(self, name)
            and not (name == "conflict_set_id" and getattr(self, name) is not None)
        ]
        if changed or already_linked:
            raise BusinessRuleError(
                "Evidence claims are append-only; add a new claim that supersedes this one "
                f"(attempted to change: {', '.join(changed + already_linked)})"
            )
