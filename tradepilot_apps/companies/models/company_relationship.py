from django.db import models
from django.db.models import F, Q

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import EvidenceBackedModel, EvidenceScope, TimestampedModel, VerificationStatus
from tradepilot_apps.common.normalizers import blank_to_none


class RelationshipType(models.TextChoices):
    PARENT_OF = "PARENT_OF"
    SUBSIDIARY_OF = "SUBSIDIARY_OF"
    BRAND_OF = "BRAND_OF"
    DUPLICATE_OF = "DUPLICATE_OF"
    CUSTOMER_OF = "CUSTOMER_OF"
    SUPPLIER_OF = "SUPPLIER_OF"
    RETAIL_PARTNER = "RETAIL_PARTNER"
    DISTRIBUTOR_OF = "DISTRIBUTOR_OF"
    COMPETITOR_OF = "COMPETITOR_OF"
    PARTNER_OF = "PARTNER_OF"


class ChannelScope(models.TextChoices):
    ONLINE_LISTING = "ONLINE_LISTING"
    PHYSICAL_STORE = "PHYSICAL_STORE"
    BOTH = "BOTH"
    UNKNOWN = "UNKNOWN"


PHYSICAL_SCOPES = (ChannelScope.PHYSICAL_STORE, ChannelScope.BOTH)


class CompanyRelationship(EvidenceBackedModel, TimestampedModel):
    """The business graph: parents, brands, customers, suppliers, retail partners, competitors.
    A counterparty that is not in the master yet is recorded by name in `related_name`."""

    company_relationship_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="relationships", verbose_name="Company")
    related_company = models.ForeignKey(
        "companies.Company", null=True, blank=True, on_delete=models.PROTECT,
        related_name="related_relationships", verbose_name="Related company",
    )
    related_name = models.CharField(max_length=255, blank=True, default="", verbose_name="Related name")
    relationship_type = models.CharField(max_length=20, choices=RelationshipType.choices, verbose_name="Relationship type")
    channel_scope = models.CharField(max_length=20, choices=ChannelScope.choices, null=True, blank=True, verbose_name="Channel scope")
    geography = models.CharField(max_length=255, null=True, blank=True, verbose_name="Geography")

    FILTERABLE = {"relationship_type", "channel_scope", "verification_status"}

    class Meta(EvidenceBackedModel.Meta):
        db_table = "company_relationship"
        ordering = ["company", "relationship_type", "company_relationship_id"]
        indexes = [
            models.Index(fields=["company", "relationship_type"], name="company_relationship_type"),
            models.Index(fields=["related_company"], name="company_relationship_related"),
        ]
        constraints = [
            *EvidenceBackedModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(related_company__isnull=False) | ~Q(related_name=""),
                name="company_relationship_has_counterparty",
            ),
            models.CheckConstraint(
                condition=Q(related_company__isnull=True) | ~Q(related_company=F("company")),
                name="company_relationship_not_self",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.company_id} {self.relationship_type} {self.related_company_id or self.related_name}"

    def save(self, *args, **kwargs) -> None:
        self.related_name = (self.related_name or "").strip()
        self.geography = blank_to_none(self.geography)
        super().save(*args, **kwargs)

    def check_verified_has_evidence(self) -> None:
        """An online listing never proves a physical store: for those scopes VERIFIED also needs a linked
        VERIFIED claim whose evidence scope is PHYSICAL_STORE."""
        super().check_verified_has_evidence()
        if self.verification_status != VerificationStatus.VERIFIED or self.channel_scope not in PHYSICAL_SCOPES:
            return
        claims = self.linked_claims()
        proof = claims.filter(
            verification_status=VerificationStatus.VERIFIED, evidence_scope=EvidenceScope.PHYSICAL_STORE
        ) if claims is not None else None
        if proof is None or not proof.exists():
            raise BusinessRuleError("A physical-store relationship is VERIFIED only with a PHYSICAL_STORE evidence claim")
