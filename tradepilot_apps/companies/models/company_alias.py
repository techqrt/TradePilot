from django.db import models

from tradepilot_apps.common.models import EvidenceBackedModel, TimestampedModel
from tradepilot_apps.common.normalizers import normalize_domain, normalize_handle, normalize_name


class AliasType(models.TextChoices):
    LEGAL_NAME = "LEGAL_NAME"
    TRADING_NAME = "TRADING_NAME"
    BRAND = "BRAND"
    FORMER_NAME = "FORMER_NAME"
    DOMAIN = "DOMAIN"
    WEBSITE_URL = "WEBSITE_URL"
    SOCIAL_HANDLE = "SOCIAL_HANDLE"


def normalize_alias(alias_type: str, value: str) -> str:
    """Domains and URLs reduce to a bare domain, handles lose the @, everything else is a name."""
    if alias_type in (AliasType.DOMAIN, AliasType.WEBSITE_URL):
        return normalize_domain(value)
    if alias_type == AliasType.SOCIAL_HANDLE:
        return normalize_handle(value)
    return normalize_name(value)


class CompanyAlias(EvidenceBackedModel, TimestampedModel):
    alias_id = models.BigAutoField(primary_key=True)
    # Pure child row: deleted with its company (companies themselves are only ever soft-deleted).
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="aliases", verbose_name="Company")
    alias_type = models.CharField(max_length=20, choices=AliasType.choices, verbose_name="Alias type")
    value = models.CharField(max_length=255, verbose_name="Value")
    normalized_value = models.CharField(max_length=255, editable=False, verbose_name="Normalized value")

    FILTERABLE = {"alias_type", "verification_status"}

    class Meta(EvidenceBackedModel.Meta):
        db_table = "company_alias"
        ordering = ["company", "alias_type", "normalized_value"]
        indexes = [models.Index(fields=["normalized_value"], name="company_alias_normalized")]
        constraints = [
            *EvidenceBackedModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["company", "alias_type", "normalized_value"], name="company_alias_unique_per_company"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.alias_type}: {self.value}"

    def save(self, *args, **kwargs) -> None:
        self.value = (self.value or "").strip()
        self.normalized_value = normalize_alias(self.alias_type, self.value)
        super().save(*args, **kwargs)
