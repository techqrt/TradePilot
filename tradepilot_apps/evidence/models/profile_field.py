from django.conf import settings
from django.db import models
from django.db.models import Q

from tradepilot_apps.common.models import TimestampedModel, VerificationStatus


class ProfileField(TimestampedModel):
    """The current value of one field for one company, built from its claims and always rebuildable from them.
    An absent row means the field has not been researched. Written only by ProfileService."""

    profile_field_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="profile_fields", verbose_name="Company")
    field_definition = models.ForeignKey(
        "dictionary.FieldDefinition", on_delete=models.PROTECT, related_name="profile_fields", verbose_name="Field"
    )
    value = models.JSONField(null=True, blank=True, verbose_name="Value")
    selected_claims = models.ManyToManyField("evidence.EvidenceClaim", blank=True, related_name="profile_fields", verbose_name="Claims behind the value")
    verification_status = models.CharField(
        max_length=20, choices=VerificationStatus.choices, default=VerificationStatus.UNVERIFIED, verbose_name="Verification status"
    )
    confidence = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Confidence (0 to 100)")
    last_verified_at = models.DateTimeField(null=True, blank=True, verbose_name="Last verified at")
    conflict_set = models.ForeignKey(
        "evidence.ConflictSet", null=True, blank=True, on_delete=models.PROTECT, related_name="profile_fields", verbose_name="Conflict set"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="profile_updates",
        verbose_name="Last changed by",
    )

    class Meta:
        db_table = "profile_field"
        ordering = ["company", "field_definition"]
        indexes = [
            models.Index(fields=["field_definition"], name="profile_field_definition"),
            models.Index(fields=["company", "verification_status"], name="profile_field_company_status"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["company", "field_definition"], name="profile_field_unique_per_company"),
            models.CheckConstraint(
                condition=Q(confidence__isnull=True) | Q(confidence__lte=100), name="profile_field_confidence_range"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.company_id} / {self.field_definition_id} ({self.verification_status})"
