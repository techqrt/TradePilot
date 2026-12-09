import hashlib
import re

from django.conf import settings
from django.db import models

from tradepilot_apps.common.models import TimestampedModel
from tradepilot_apps.common.normalizers import normalize_email, normalize_name


def name_hash(name: str) -> str:
    return hashlib.sha256(normalize_name(name).replace(" ", "").encode()).hexdigest()


def email_hash(email: str) -> str:
    return hashlib.sha256(normalize_email(email).encode()).hexdigest()


class ErasedPerson(TimestampedModel):
    """That a person was erased, so research does not collect them again. Only one-way hashes are kept, never the name or address."""

    erased_person_id = models.BigAutoField(primary_key=True)
    name_hash = models.CharField(max_length=64, db_index=True, verbose_name="Name hash")
    email_hash = models.CharField(max_length=64, null=True, blank=True, db_index=True, verbose_name="Email hash")
    erased_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="erasures", verbose_name="Erased by")
    claims_removed = models.PositiveIntegerField(default=0, verbose_name="Claims removed")
    rows_scrubbed = models.PositiveIntegerField(default=0, verbose_name="Other rows scrubbed")

    class Meta:
        db_table = "erased_person"
        ordering = ["-created_at", "-erased_person_id"]

    def __str__(self) -> str:
        return f"Erasure {self.pk}"

    @staticmethod
    def blocks(name: str = "", email: str = "") -> bool:
        if name.strip() and ErasedPerson.objects.filter(name_hash=name_hash(name)).exists():
            return True
        return bool(email.strip()) and ErasedPerson.objects.filter(email_hash=email_hash(email)).exists()

    @staticmethod
    def blocks_value(value) -> bool:
        """A field value that names, or holds the address of, an erased person ('Name', or 'Name, Title, email')."""
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str) and (ErasedPerson.blocks(name=item.split(",")[0]) or any(
                    ErasedPerson.blocks(email=found) for found in re.findall(r"[^\s,;]+@[^\s,;]+", item))):
                return True
        return False
