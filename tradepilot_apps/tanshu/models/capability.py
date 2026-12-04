from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import Exact

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError, ValidationErrors
from tradepilot_apps.common.model_helpers import apply_fields, case_insensitive, validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import SoftDeleteModel, TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none

LIST_COLUMNS = ("materials", "target_markets", "certifications")


def clean_text_list(name: str, value) -> list[str]:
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

    # ---- data access ----

    UPDATABLE = {
        "category", "product_name", "description", "materials", "moq_min", "moq_max", "price_min", "price_max", "price_currency",
        "target_markets", "certifications", "differentiators", "lead_time_days",
    }
    FILTERABLE = {"category"}

    @staticmethod
    def create(category: str, product_name: str, created_by_id: int, **optional) -> "TanshuCapability":
        capability = TanshuCapability(category=category, product_name=product_name, created_by_id=created_by_id)
        apply_fields(capability, optional, TanshuCapability.UPDATABLE)
        capability._check_values()
        capability.save()
        return capability

    @staticmethod
    def update(capability_id: int, fields: dict) -> "TanshuCapability":
        """Changes only the given columns; a key set to None clears that column."""
        capability = TanshuCapability._get_active(capability_id)
        apply_fields(capability, fields, TanshuCapability.UPDATABLE)
        capability._check_values()
        capability.save()
        return capability

    @staticmethod
    def remove(capability_id: int) -> None:
        capability = TanshuCapability._get_active(capability_id)
        capability.is_active = False
        capability.save()

    @staticmethod
    def get(capability_id: int, values: list[str]) -> dict | None:
        return TanshuCapability.objects.filter(capability_id=capability_id, is_active=True).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        from_date=None,
        to_date=None,
        named_filters: dict | None = None,
    ) -> list[dict]:
        """Active capabilities, by category then product. `search_key` looks at the product, the category and the description."""
        filters = validated_filter(filter_key, filter_value, TanshuCapability.FILTERABLE, TanshuCapability)
        named = validated_named_filters(named_filters, TanshuCapability.FILTERABLE)
        if "category" in named:  # people type a category in any case
            named["category__iexact"] = named.pop("category")
        rows = TanshuCapability.objects.filter(is_active=True, **filters, **named)
        if search_key.strip():
            term = search_key.strip()
            rows = rows.filter(Q(product_name__icontains=term) | Q(category__icontains=term) | Q(description__icontains=term))
        if from_date:
            rows = rows.filter(created_at__gte=from_date)
        if to_date:
            rows = rows.filter(created_at__lte=to_date)
        order = validated_ordering(TanshuCapability, ordering) if ordering else ["category", "product_name", "capability_id"]
        return list(rows.order_by(*case_insensitive(order, {"category", "product_name"})).values(*values))

    @staticmethod
    def _get_active(capability_id: int) -> "TanshuCapability":
        capability = TanshuCapability.objects.filter(capability_id=capability_id, is_active=True).first()
        if capability is None:
            raise NotFoundError(Constants.capability_not_found)
        return capability

    def _check_values(self) -> None:
        """What the database CHECKs also hold, said in words (and judged on the row as it would be after the change)."""
        self.price_currency = blank_to_none((self.price_currency or "").strip().upper())
        problems = []
        if self.moq_min is not None and self.moq_max is not None and self.moq_min > self.moq_max:
            problems.append({"moq_min": [Constants.moq_range]})
        if self.price_min is not None and self.price_max is not None and self.price_min > self.price_max:
            problems.append({"price_min": [Constants.price_range]})
        if (self.price_min is not None or self.price_max is not None) and self.price_currency is None:
            problems.append({"price_currency": [Constants.price_needs_currency]})
        if problems:
            raise ValidationErrors(problems)

    def __str__(self) -> str:
        return f"{self.category}: {self.product_name}"

    def save(self, *args, **kwargs) -> None:
        self.category = (self.category or "").strip()
        self.product_name = (self.product_name or "").strip()
        self.description = (self.description or "").strip()
        self.differentiators = (self.differentiators or "").strip()
        self.price_currency = blank_to_none((self.price_currency or "").strip().upper())
        for name in LIST_COLUMNS:
            setattr(self, name, clean_text_list(name, getattr(self, name)))
        super().save(*args, **kwargs)
