from django.db import models

from tradepilot_apps.common.models import TimestampedModel


class LegalEntityRegistryPage(TimestampedModel):
    """One page of one GLEIF dataset about a legal entity, kept exactly as GLEIF returned it, so nothing is lost between what the
    registry says and what the profile shows. Public CC0 data. A cache: old pages are replaced when the data is read again."""

    registry_page_id = models.BigAutoField(primary_key=True)
    legal_entity = models.ForeignKey("companies.LegalEntity", on_delete=models.CASCADE, related_name="registry_pages", verbose_name="Legal entity")
    dataset = models.CharField(max_length=80, verbose_name="Dataset")
    page_number = models.PositiveIntegerField(default=1, verbose_name="Page")
    source_url = models.CharField(max_length=1000, verbose_name="Source URL")
    payload = models.JSONField(null=True, blank=True, verbose_name="Response")
    row_count = models.PositiveIntegerField(default=0, verbose_name="Rows on this page")
    total_rows = models.PositiveIntegerField(null=True, blank=True, verbose_name="Rows in the whole dataset")
    next_url = models.CharField(max_length=1000, blank=True, default="", verbose_name="Next page URL")
    failed_attempts = models.PositiveSmallIntegerField(default=0, verbose_name="Failed attempts (0 when the page was read)")

    class Meta:
        db_table = "legal_entity_registry_page"
        ordering = ["legal_entity", "dataset", "page_number"]
        constraints = [models.UniqueConstraint(fields=["legal_entity", "dataset", "page_number"], name="registry_page_unique")]

    def __str__(self) -> str:
        return f"{self.legal_entity_id} {self.dataset} page {self.page_number}"
