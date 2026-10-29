from django.db import models
from django.db.models import F, Q

from tradepilot_apps.common.models import EvidenceBackedModel, TimestampedModel


class LegalRelationshipType(models.TextChoices):
    DIRECT_PARENT = "DIRECT_PARENT"
    ULTIMATE_PARENT = "ULTIMATE_PARENT"


class LegalEntityRelationship(EvidenceBackedModel, TimestampedModel):
    legal_entity_relationship_id = models.BigAutoField(primary_key=True)
    child = models.ForeignKey("companies.LegalEntity", on_delete=models.PROTECT, related_name="parent_links", verbose_name="Child")
    parent = models.ForeignKey("companies.LegalEntity", on_delete=models.PROTECT, related_name="child_links", verbose_name="Parent")
    relationship_type = models.CharField(max_length=20, choices=LegalRelationshipType.choices, verbose_name="Relationship type")

    class Meta(EvidenceBackedModel.Meta):
        db_table = "legal_entity_relationship"
        ordering = ["child", "relationship_type", "parent"]
        constraints = [
            *EvidenceBackedModel.Meta.constraints,
            models.CheckConstraint(condition=~Q(child=F("parent")), name="legal_entity_relationship_child_not_parent"),
            models.UniqueConstraint(fields=["child", "parent", "relationship_type"], name="legal_entity_relationship_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.child_id} -> {self.parent_id} ({self.relationship_type})"
