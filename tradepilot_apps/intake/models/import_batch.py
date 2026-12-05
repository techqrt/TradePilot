from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import Q

from tradepilot_apps.common.model_helpers import validated_filter, validated_ordering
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
    columns = models.JSONField(default=list, verbose_name="Column names")
    mapping = models.JSONField(default=dict, blank=True, verbose_name="Field mapping")  # import field -> column name
    imported_count = models.PositiveIntegerField(default=0, verbose_name="Imported rows")
    skipped_count = models.PositiveIntegerField(default=0, verbose_name="Skipped rows")
    failed_count = models.PositiveIntegerField(default=0, verbose_name="Failed rows")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="import_batches", editable=False,
        verbose_name="Created by",
    )

    FILTERABLE = {"status", "created_by_id"}

    class Meta:
        db_table = "import_batch"
        ordering = ["-created_at", "-batch_id"]
        constraints = [models.CheckConstraint(condition=Q(row_count__gte=0), name="import_batch_row_count_not_negative")]

    def __str__(self) -> str:
        return f"{self.file_name} ({self.status})"

    # ---- data access ----

    @staticmethod
    def get(batch_id: int, values: list[str]) -> dict | None:
        return ImportBatch.objects.filter(pk=batch_id).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        created_by_id: int | None = None,
    ) -> list[dict]:
        """`created_by_id` limits the list to one person's uploads; None shows everyone's."""
        batches = ImportBatch.objects.filter(**validated_filter(filter_key, filter_value, ImportBatch.FILTERABLE, ImportBatch))
        if created_by_id is not None:
            batches = batches.filter(created_by_id=created_by_id)
        if search_key.strip():
            batches = batches.filter(file_name__icontains=search_key.strip())
        if from_date:
            batches = batches.filter(created_at__gte=from_date)
        if to_date:
            batches = batches.filter(created_at__lte=to_date)
        return list(batches.order_by(*validated_ordering(ImportBatch, ordering)).values(*values))
