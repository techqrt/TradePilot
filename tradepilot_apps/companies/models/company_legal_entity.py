from django.conf import settings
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
    # A person's decision to confirm or reject this link; empty while it is only a candidate.
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="entity_decisions", verbose_name="Decided by"
    )
    decided_at = models.DateTimeField(null=True, blank=True, verbose_name="Decided at")
    decision_note = models.CharField(max_length=500, blank=True, default="", verbose_name="Decision note")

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
