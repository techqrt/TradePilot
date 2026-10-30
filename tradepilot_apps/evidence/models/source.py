from django.db import models
from django.utils import timezone

from tradepilot_apps.common.models import ComplianceStatus, ProviderCode, SourceType, TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none


class Source(TimestampedModel):
    """Where evidence came from. One source backs many claims. `RESTRICTED` sources are hidden by default."""

    source_id = models.BigAutoField(primary_key=True)
    source_type = models.CharField(max_length=25, choices=SourceType.choices, verbose_name="Source type")
    url = models.URLField(max_length=2000, null=True, blank=True, verbose_name="URL")
    title = models.CharField(max_length=500, verbose_name="Title")
    publisher = models.CharField(max_length=255, null=True, blank=True, verbose_name="Publisher")
    provider = models.CharField(max_length=20, choices=ProviderCode.choices, null=True, blank=True, verbose_name="Provider")
    source_date = models.DateField(null=True, blank=True, verbose_name="Published on")
    retrieved_at = models.DateTimeField(default=timezone.now, verbose_name="Retrieved at")
    content_hash = models.CharField(max_length=128, null=True, blank=True, verbose_name="Content hash")
    snapshot_ref = models.CharField(max_length=500, null=True, blank=True, verbose_name="Snapshot reference")
    compliance_status = models.CharField(
        max_length=20, choices=ComplianceStatus.choices, default=ComplianceStatus.REVIEW_REQUIRED, verbose_name="Compliance status"
    )
    access_note = models.TextField(null=True, blank=True, verbose_name="Access note")

    class Meta:
        db_table = "source"
        ordering = ["-retrieved_at", "-source_id"]
        indexes = [
            models.Index(fields=["url"], name="source_url"),
            models.Index(fields=["source_type", "compliance_status"], name="source_type_compliance"),
        ]

    def __str__(self) -> str:
        return f"{self.source_type}: {self.title}"

    def save(self, *args, **kwargs) -> None:
        for name in ("url", "publisher", "content_hash", "snapshot_ref", "access_note"):
            setattr(self, name, blank_to_none(getattr(self, name)))
        super().save(*args, **kwargs)
