from django.conf import settings
from django.db import models
from django.db.models import Q

from tradepilot_apps.common.models import TimestampedModel


class BatchStatus(models.TextChoices):
    PENDING = "PENDING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


class ImportBatch(TimestampedModel):
    """One uploaded file of prospects. Each imported row becomes its own company and scoring record."""

    batch_id = models.BigAutoField(primary_key=True)
    file_name = models.CharField(max_length=255, verbose_name="File name")
    row_count = models.PositiveIntegerField(default=0, verbose_name="Row count")
    status = models.CharField(max_length=10, choices=BatchStatus.choices, default=BatchStatus.PENDING, verbose_name="Status")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="import_batches", editable=False,
        verbose_name="Created by",
    )

    class Meta:
        db_table = "import_batch"
        ordering = ["-created_at", "-batch_id"]
        constraints = [models.CheckConstraint(condition=Q(row_count__gte=0), name="import_batch_row_count_not_negative")]

    def __str__(self) -> str:
        return f"{self.file_name} ({self.status})"
