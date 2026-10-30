from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import Exact

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import SoftDeleteModel, TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none

LIST_COLUMNS = ("materials", "target_markets", "certifications")


class TanshuCapability(TimestampedModel, SoftDeleteModel):
    """What Tanshu can make and supply: internal master data entered by Tanshu staff. The table starts empty and
    nothing is invented. Product opportunities are compared against these rows."""

    capability_id = models.BigAutoField(primary_key=True)
    category = models.CharField(max_length=255, verbose_name="Category")
    product_name = models.CharField(max_length=255, verbose_name="Product name")
    description = models.TextField(blank=True, default="", verbose_name="Description")
    materials = models.JSONField(default=list, blank=True, verbose_name="Materials")
    moq_min = models.PositiveIntegerField(null=True, blank=True, verbose_name="Minimum order quantity (low)")
    moq_max = models.PositiveIntegerField(null=True, blank=True, verbose_name="Minimum order quantity (high)")
    price_min = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True, verbose_name="Price (low)")
    price_max = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True, verbose_name="Price (high)")
    price_currency = models.CharField(max_length=3, null=True, blank=True, verbose_name="Price currency")
    target_markets = models.JSONField(default=list, blank=True, verbose_name="Target markets")
    certifications = models.JSONField(default=list, blank=True, verbose_name="Certifications")
    differentiators = models.TextField(blank=True, default="", verbose_name="Differentiators")
    lead_time_days = models.PositiveIntegerField(null=True, blank=True, verbose_name="Lead time (days)")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_capabilities", editable=False,
        verbose_name="Created by",
    )

    class Meta:
        db_table = "tanshu_capability"
        ordering = ["category", "product_name", "capability_id"]
        indexes = [models.Index(fields=["category"], name="tanshu_capability_category")]
        constraints = [
            models.CheckConstraint(
                condition=Q(moq_min__isnull=True) | Q(moq_max__isnull=True) | Q(moq_min__lte=models.F("moq_max")),
                name="tanshu_capability_moq_order",
            ),
            models.CheckConstraint(
                condition=Q(price_min__isnull=True) | Q(price_max__isnull=True) | Q(price_min__lte=models.F("price_max")),
                name="tanshu_capability_price_order",
            ),
            models.CheckConstraint(
                condition=Q(price_min__isnull=True) | Q(price_min__gte=0), name="tanshu_capability_price_min_not_negative"
            ),
            models.CheckConstraint(
                condition=Q(price_max__isnull=True) | Q(price_max__gte=0), name="tanshu_capability_price_max_not_negative"
            ),
            models.CheckConstraint(
                condition=(Q(price_min__isnull=True) & Q(price_max__isnull=True)) | Q(price_currency__isnull=False),
                name="tanshu_capability_price_needs_currency",
            ),
            models.CheckConstraint(
                condition=Q(price_currency__isnull=True) | Q(Exact(Length("price_currency"), 3)),
                name="tanshu_capability_currency_is_three_letters",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.category}: {self.product_name}"

    def save(self, *args, **kwargs) -> None:
        self.category = (self.category or "").strip()
        self.product_name = (self.product_name or "").strip()
        self.price_currency = blank_to_none((self.price_currency or "").strip().upper())
        for name in LIST_COLUMNS:
            setattr(self, name, self._clean_list(name, getattr(self, name)))
        super().save(*args, **kwargs)

    @staticmethod
    def _clean_list(name: str, value) -> list[str]:
        """A list of short text values, trimmed, without blanks or repeats (keeps the first spelling)."""
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise BusinessRuleError(f"{name} must be a list of text values")
        seen: dict[str, str] = {}
        for item in value:
            text = item.strip()
            if text:
                seen.setdefault(text.lower(), text)
        return list(seen.values())
