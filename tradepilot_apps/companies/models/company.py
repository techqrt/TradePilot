from datetime import datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import Exact
from django.utils import timezone

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError, ValidationErrors
from tradepilot_apps.common.model_helpers import (
    apply_fields,
    case_insensitive,
    validated_filter,
    validated_named_filters,
    validated_ordering,
)
from tradepilot_apps.common.models import SoftDeleteModel, TimestampedModel
from tradepilot_apps.common.normalizers import (
    blank_to_none,
    is_valid_domain,
    normalize_country_code,
    normalize_domain,
    normalize_name,
)


class EntityKind(models.TextChoices):
    COMPANY = "COMPANY"
    BRAND = "BRAND"
    BOTH = "BOTH"
    UNRESOLVED = "UNRESOLVED"


class Company(TimestampedModel, SoftDeleteModel):
    """The master record. A "prospect" is just a company in the sales funnel; there is no separate table.
    Everything beyond these typed columns is a dictionary field."""

    company_id = models.BigAutoField(primary_key=True)
    display_name = models.CharField(max_length=255, verbose_name="Display name")
    normalized_name = models.CharField(max_length=255, editable=False, verbose_name="Normalized name")
    entity_kind = models.CharField(
        max_length=20, choices=EntityKind.choices, default=EntityKind.UNRESOLVED, verbose_name="Entity kind"
    )
    primary_domain = models.CharField(max_length=255, null=True, blank=True, verbose_name="Primary domain")
    country_code = models.CharField(max_length=2, null=True, blank=True, verbose_name="Country code")
    identity_confidence = models.PositiveSmallIntegerField(
        null=True, blank=True, editable=False, verbose_name="Identity confidence (0 to 100)"
    )
    identity_resolved_at = models.DateTimeField(null=True, blank=True, editable=False, verbose_name="Identity resolved at")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="owned_companies", verbose_name="Sales owner",
    )
    external_ref = models.CharField(max_length=255, null=True, blank=True, verbose_name="External reference")
    merged_into = models.ForeignKey(
        "self", null=True, blank=True, editable=False, on_delete=models.PROTECT,
        related_name="merged_duplicates", verbose_name="Merged into",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_companies",
        editable=False, verbose_name="Created by",
    )

    # Columns a person may change through update(). identity_confidence, identity_resolved_at and
    # merged_into are written by the system or by a confirmed merge, never through this list.
    UPDATABLE = {"display_name", "entity_kind", "primary_domain", "country_code", "owner_id", "external_ref"}
    FILTERABLE = {"entity_kind", "country_code", "owner_id", "is_active", "created_by_id"}

    class Meta:
        db_table = "company"
        ordering = ["display_name", "company_id"]
        indexes = [
            models.Index(fields=["primary_domain"], name="company_primary_domain"),
            models.Index(fields=["normalized_name"], name="company_normalized_name"),
            models.Index(fields=["owner"], name="company_owner"),
            models.Index(fields=["is_active", "display_name"], name="company_active_name"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(identity_confidence__isnull=True) | Q(identity_confidence__gte=0, identity_confidence__lte=100),
                name="company_identity_confidence_range",
            ),
            models.CheckConstraint(
                condition=Q(country_code__isnull=True) | Q(Exact(Length("country_code"), 2)),
                name="company_country_code_format",
            ),
            models.CheckConstraint(
                condition=Q(merged_into__isnull=True) | ~Q(merged_into=models.F("company_id")),
                name="company_not_merged_into_self",
            ),
            models.CheckConstraint(
                condition=Q(identity_resolved_at__isnull=True) | Q(identity_confidence__isnull=False),
                name="company_resolved_needs_confidence",
            ),
        ]

    def __str__(self) -> str:
        return self.display_name

    def clean(self) -> None:
        super().clean()
        domain = normalize_domain(self.primary_domain)
        if domain and not is_valid_domain(domain):
            raise ValidationError({"primary_domain": "Enter a valid domain such as example.com"})

    def save(self, *args, **kwargs) -> None:
        self.display_name = (self.display_name or "").strip()
        self.normalized_name = normalize_name(self.display_name)
        self.primary_domain = blank_to_none(normalize_domain(self.primary_domain))
        self.country_code = blank_to_none(normalize_country_code(self.country_code))
        self.external_ref = blank_to_none(self.external_ref)
        super().save(*args, **kwargs)

    # ---- data access: views call these; they do not build querysets themselves ----

    @staticmethod
    def create(display_name: str, created_by_id: int, **optional) -> "Company":
        company = Company(display_name=display_name, created_by_id=created_by_id)
        apply_fields(company, optional, Company.UPDATABLE)
        company.save()
        return company

    @staticmethod
    def update(company_id: int, fields: dict) -> "Company":
        """Changes only the given columns; a key set to None clears that column."""
        company = Company._get_active(company_id)
        apply_fields(company, fields, Company.UPDATABLE)
        company.save()
        return company

    @staticmethod
    def remove(company_id: int) -> None:
        """Soft delete: the row stays for audit and for everything that points at it."""
        company = Company._get_active(company_id)
        company.is_active = False
        company.save()

    @staticmethod
    def restore(company_id: int) -> "Company":
        """Brings a soft-deleted company back, with everything that was kept."""
        company = Company.objects.filter(pk=company_id).first()
        if company is None:
            raise NotFoundError("Company not found")
        if company.merged_into_id is not None:
            raise BusinessRuleError(Constants.company_merged)
        if company.is_active:
            raise BusinessRuleError(Constants.company_not_deleted)
        company.is_active = True
        company.save()
        return company

    @staticmethod
    def record_identity(company_id: int, confidence: int, resolved: bool = False) -> "Company":
        """The only way identity_confidence is set. Called by entity resolution (research, or a person confirming a legal entity),
        never from a value a person types."""
        if not 0 <= confidence <= 100:
            raise ValidationErrors(["identity_confidence must be between 0 and 100"])
        company = Company._get_active(company_id)
        company.identity_confidence = confidence
        company.identity_resolved_at = timezone.now() if resolved else company.identity_resolved_at
        company.save()
        return company

    @staticmethod
    def mark_merged(duplicate_id: int, survivor_id: int) -> None:
        """Hides the duplicate behind the survivor. Called only by a confirmed merge; there is no way back (restore refuses)."""
        duplicate = Company._get_active(duplicate_id)
        duplicate.merged_into_id = survivor_id
        duplicate.is_active = False
        duplicate.save()

    @staticmethod
    def clear_identity(company_id: int) -> "Company":
        """Back to unknown: the confirmation the confidence rested on was withdrawn."""
        company = Company._get_active(company_id)
        company.identity_confidence = None
        company.identity_resolved_at = None
        company.save()
        return company

    @staticmethod
    def get(company_id: int, values: list[str]) -> dict | None:
        return Company.objects.filter(company_id=company_id, is_active=True).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        named_filters: dict | None = None,
    ) -> list[dict]:
        """`values`, `ordering`, `filter_key` and the keys of `named_filters` must be column names;
        anything else is rejected. `named_filters` are several equality filters at once (country and owner)."""
        filters = validated_filter(filter_key, filter_value, Company.FILTERABLE, Company)
        filters.update(validated_named_filters(named_filters, Company.FILTERABLE))
        filters.setdefault("is_active", True)
        companies = Company.objects.filter(**filters)
        if from_date:
            companies = companies.filter(created_at__gte=from_date)
        if to_date:
            companies = companies.filter(created_at__lte=to_date)
        if search_key.strip():  # a blank search box means no search, not "match nothing"
            companies = companies.filter(Company._search_condition(search_key)).distinct()
        order = case_insensitive(validated_ordering(Company, ordering), {"display_name"})
        return list(companies.order_by(*order).values(*values))

    @staticmethod
    def _search_condition(search_key: str) -> Q:
        """Name or domain, also looking at aliases. Normalized forms only, so it is case-insensitive on every database."""
        name, domain = normalize_name(search_key), normalize_domain(search_key)
        condition = Q(pk__in=[])  # a search that normalizes to nothing matches nothing, not everything
        if name:
            condition |= Q(normalized_name__contains=name) | Q(aliases__normalized_value__contains=name)
        if domain:
            condition |= Q(primary_domain__contains=domain) | Q(aliases__normalized_value__contains=domain)
        return condition

    @staticmethod
    def get_active(company_id: int) -> "Company":
        """The active company as an object, for services that take one. Raises NotFoundError."""
        return Company._get_active(company_id)

    @staticmethod
    def _get_active(company_id: int) -> "Company":
        company = Company.objects.filter(company_id=company_id, is_active=True).first()
        if company is None:
            raise NotFoundError("Company not found")
        return company
