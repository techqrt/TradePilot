from django.conf import settings
from django.db import models
from django.db.models import Q

from tradepilot_apps.common.model_helpers import apply_fields
from tradepilot_apps.common.models import TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none
from tradepilot_apps.tanshu.models.capability import clean_text_list

PROFILE_ID = 1
PROFILE_LISTS = ("target_customer_types", "target_markets")
PROFILE_TEXTS = ("overview", "sales_strengths", "sourcing_strengths")


class TanshuProfile(TimestampedModel):
    """What Tanshu says about itself: one record, written by Tanshu staff. Internal master data, never sent to a model."""

    profile_id = models.PositiveSmallIntegerField(primary_key=True, default=PROFILE_ID, editable=False)
    company_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="Company name")
    website = models.URLField(max_length=500, null=True, blank=True, verbose_name="Website")
    overview = models.TextField(blank=True, default="", verbose_name="Overview")
    target_customer_types = models.JSONField(default=list, blank=True, verbose_name="Target customer types")
    target_markets = models.JSONField(default=list, blank=True, verbose_name="Target markets")
    sales_strengths = models.TextField(blank=True, default="", verbose_name="Sales strengths")
    sourcing_strengths = models.TextField(blank=True, default="", verbose_name="Sourcing strengths")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="tanshu_profile_updates",
        editable=False, verbose_name="Last changed by",
    )

    class Meta:
        db_table = "tanshu_profile"
        constraints = [models.CheckConstraint(condition=Q(profile_id=PROFILE_ID), name="tanshu_profile_only_one")]

    def __str__(self) -> str:
        return self.company_name or "Tanshu profile"

    def save(self, *args, **kwargs) -> None:
        self.company_name = blank_to_none((self.company_name or "").strip())
        self.website = blank_to_none((self.website or "").strip())
        for name in PROFILE_TEXTS:
            setattr(self, name, (getattr(self, name) or "").strip())
        for name in PROFILE_LISTS:
            setattr(self, name, clean_text_list(name, getattr(self, name)))
        super().save(*args, **kwargs)

    # ---- data access ----

    UPDATABLE = {"company_name", "website", "overview", "target_customer_types", "target_markets", "sales_strengths", "sourcing_strengths"}

    @staticmethod
    def get(values: list[str]) -> dict | None:
        """None while nobody has saved it yet."""
        return TanshuProfile.objects.filter(pk=PROFILE_ID).values(*values).first()

    @staticmethod
    def save_fields(fields: dict, user_id: int) -> "TanshuProfile":
        """Creates the record on the first save; afterwards changes only the given columns."""
        profile = TanshuProfile.objects.filter(pk=PROFILE_ID).first() or TanshuProfile(profile_id=PROFILE_ID)
        apply_fields(profile, fields, TanshuProfile.UPDATABLE)
        profile.updated_by_id = user_id
        profile.save()
        return profile
