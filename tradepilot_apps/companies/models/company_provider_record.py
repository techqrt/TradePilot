from django.db import models

from tradepilot_apps.common.models import ProviderCode, TimestampedModel


class CompanyProviderRecord(TimestampedModel):
    """What a paid or licensed data provider returned about a company, kept as received so nothing is lost and so the same data is not
    bought twice. A cache: replaced when it is read again. Never holds the provider's records about individual people."""

    provider_record_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="provider_records", verbose_name="Company")
    provider_code = models.CharField(max_length=20, choices=ProviderCode.choices, verbose_name="Provider")
    dataset = models.CharField(max_length=40, verbose_name="Dataset")
    payload = models.JSONField(null=True, blank=True, verbose_name="Response")

    class Meta:
        db_table = "company_provider_record"
        ordering = ["company", "provider_code", "dataset"]
        constraints = [models.UniqueConstraint(fields=["company", "provider_code", "dataset"], name="company_provider_record_unique")]

    def __str__(self) -> str:
        return f"{self.company_id} {self.provider_code} {self.dataset}"
