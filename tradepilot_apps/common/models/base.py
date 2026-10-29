from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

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
    know better (a user note, an AI suggestion) override the default. A subclass that defines
    its own Meta must inherit `EvidenceBackedModel.Meta` to keep the confidence constraint.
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
    evidence_claims = models.ManyToManyField(
        "evidence.EvidenceClaim",
        blank=True,
        related_name="%(app_label)s_%(class)s_set",
        verbose_name="Evidence claims",
    )

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=models.Q(confidence__isnull=True) | models.Q(confidence__gte=0, confidence__lte=100),
                name="%(app_label)s_%(class)s_confidence_range",
            )
        ]
