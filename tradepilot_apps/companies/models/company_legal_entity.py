from django.db import models
from django.db.models import Q

from tradepilot_apps.common.models import EvidenceBackedModel, TimestampedModel


class LinkType(models.TextChoices):
    PRIMARY = "PRIMARY"
    CANDIDATE = "CANDIDATE"
    REJECTED = "REJECTED"


class CompanyLegalEntity(EvidenceBackedModel, TimestampedModel):
    company_legal_entity_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="legal_entity_links", verbose_name="Company")
    legal_entity = models.ForeignKey("companies.LegalEntity", on_delete=models.PROTECT, related_name="company_links", verbose_name="Legal entity")
    link_type = models.CharField(max_length=10, choices=LinkType.choices, default=LinkType.CANDIDATE, verbose_name="Link type")

    class Meta(EvidenceBackedModel.Meta):
        db_table = "company_legal_entity"
        ordering = ["company", "link_type", "company_legal_entity_id"]
        constraints = [
            *EvidenceBackedModel.Meta.constraints,
            models.UniqueConstraint(fields=["company", "legal_entity"], name="company_legal_entity_unique_pair"),
            models.UniqueConstraint(
                fields=["company"], condition=Q(link_type="PRIMARY"), name="company_legal_entity_one_primary"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.company_id} {self.link_type} {self.legal_entity_id}"
