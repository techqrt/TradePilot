from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models.enums import VerificationStatus


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created at")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated at")

    class Meta:
        abstract = True


class SoftDeleteModel(models.Model):
    """Rows are deactivated, never deleted. Lists filter on `is_active`."""

    is_active = models.BooleanField(default=True, verbose_name="Is active")

    class Meta:
        abstract = True


class EvidenceBackedModel(models.Model):
    """For every structured table that asserts something about a company.

    The status defaults to UNVERIFIED so a new row never looks like a fact; subclasses that
    know better (a user note, an AI suggestion) override the default.

    A subclass that defines its own Meta must inherit `EvidenceBackedModel.Meta` and keep
    `*EvidenceBackedModel.Meta.constraints` in its own constraints list.

    The link to evidence claims (`evidence_claims`, many-to-many) is added in slice S4, once the claim
    table exists (design lock L21). Until then no row can be VERIFIED, because VERIFIED needs a linked
    VERIFIED claim and none can be linked.
    """

    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.UNVERIFIED,
        verbose_name="Verification status",
    )
    confidence = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="Confidence (0 to 100)",
    )
    last_verified_at = models.DateTimeField(null=True, blank=True, verbose_name="Last verified at")

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=models.Q(confidence__isnull=True) | models.Q(confidence__gte=0, confidence__lte=100),
                name="%(app_label)s_%(class)s_confidence_range",
            )
        ]

    def clean(self) -> None:
        super().clean()
        try:
            self.check_verified_has_evidence()
        except BusinessRuleError as error:
            raise ValidationError({"verification_status": error.message}) from error

    def save(self, *args, **kwargs) -> None:
        self.check_verified_has_evidence()
        super().save(*args, **kwargs)

    def linked_claims(self):
        """The evidence claims behind this row, or None while the claim link does not exist (before S4)."""
        manager = getattr(self, "evidence_claims", None)
        return manager.all() if manager is not None and self.pk else None

    def check_verified_has_evidence(self) -> None:
        """VERIFIED is never a flag: it needs at least one linked claim that is itself VERIFIED."""
        if self.verification_status != VerificationStatus.VERIFIED:
            return
        claims = self.linked_claims()
        if claims is None or not claims.filter(verification_status=VerificationStatus.VERIFIED).exists():
            raise BusinessRuleError("VERIFIED needs at least one linked VERIFIED evidence claim")
