from django.db import models
from django.db.models import Q
from django.utils import timezone

from tradepilot_apps.common.models import ProviderCode, TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none


class ProviderConfig(TimestampedModel):
    """Non-secret flags for an outside provider. No keys, ever: keys live only in environment variables.
    Everything ships off and unverified because the documents do not confirm API access, quotas or capabilities."""

    provider_config_id = models.BigAutoField(primary_key=True)
    provider_code = models.CharField(max_length=20, choices=ProviderCode.choices, unique=True, verbose_name="Provider")
    is_enabled = models.BooleanField(default=False, verbose_name="Is enabled")
    access_verified = models.BooleanField(default=False, verbose_name="Access verified")
    access_verified_at = models.DateTimeField(null=True, blank=True, verbose_name="Access verified at")
    rate_limit_per_minute = models.PositiveIntegerField(null=True, blank=True, verbose_name="Rate limit per minute")
    license_notes = models.TextField(blank=True, default="", verbose_name="License notes")
    terms_url = models.URLField(max_length=2000, null=True, blank=True, verbose_name="Terms URL")

    class Meta:
        db_table = "provider_config"
        ordering = ["provider_code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(rate_limit_per_minute__isnull=True) | Q(rate_limit_per_minute__gte=1),
                name="provider_config_rate_limit_positive",
            ),
            models.CheckConstraint(
                condition=Q(access_verified=False) | Q(access_verified_at__isnull=False), name="provider_config_verified_has_time"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider_code} ({'enabled' if self.is_enabled else 'disabled'})"

    def save(self, *args, **kwargs) -> None:
        self.terms_url = blank_to_none(self.terms_url)
        # The time is kept only while the access is verified, so it always means "verified on this date".
        if self.access_verified and self.access_verified_at is None:
            self.access_verified_at = timezone.now()
        elif not self.access_verified:
            self.access_verified_at = None
        super().save(*args, **kwargs)
