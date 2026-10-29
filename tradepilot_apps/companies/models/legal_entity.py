from django.db import models
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import Exact

from tradepilot_apps.common.models import EvidenceBackedModel, TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none


class EntityStatus(models.TextChoices):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    UNKNOWN = "UNKNOWN"


class LegalEntity(EvidenceBackedModel, TimestampedModel):
    """A registered legal entity (GLEIF or a registry). Distinct from a Company: one company may map to
    several candidate entities, and which one is the real one is an evidence-backed decision."""

    legal_entity_id = models.BigAutoField(primary_key=True)
    lei = models.CharField(max_length=20, unique=True, null=True, blank=True, verbose_name="LEI")
    legal_name = models.CharField(max_length=255, verbose_name="Legal name")
    jurisdiction = models.CharField(max_length=255, verbose_name="Jurisdiction")
    registration_number = models.CharField(max_length=255, null=True, blank=True, verbose_name="Registration number")
    registry_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="Registry name")
    legal_form = models.CharField(max_length=255, null=True, blank=True, verbose_name="Legal form")
    entity_status = models.CharField(
        max_length=10, choices=EntityStatus.choices, default=EntityStatus.UNKNOWN, verbose_name="Entity status"
    )
    registered_address = models.TextField(null=True, blank=True, verbose_name="Registered address")

    class Meta(EvidenceBackedModel.Meta):
        db_table = "legal_entity"
        ordering = ["legal_name", "legal_entity_id"]
        indexes = [models.Index(fields=["jurisdiction", "registration_number"], name="legal_entity_registration")]
        constraints = [
            *EvidenceBackedModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(lei__isnull=True) | Q(Exact(Length("lei"), 20)), name="legal_entity_lei_length"
            ),
        ]

    def __str__(self) -> str:
        return self.legal_name

    def save(self, *args, **kwargs) -> None:
        lei = blank_to_none(self.lei)
        self.lei = lei.upper() if lei else None
        for name in ("registration_number", "registry_name", "legal_form", "registered_address"):
            setattr(self, name, blank_to_none(getattr(self, name)))
        super().save(*args, **kwargs)
