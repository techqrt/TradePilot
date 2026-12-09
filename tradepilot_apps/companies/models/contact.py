from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from tradepilot_apps.common.model_helpers import (
    apply_fields,
    case_insensitive,
    validated_filter,
    validated_named_filters,
    validated_ordering,
)
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.models import Channel, EvidenceBackedModel, SoftDeleteModel, TimestampedModel, VerificationStatus
from tradepilot_apps.common.normalizers import blank_to_none, normalize_email
from tradepilot_apps.companies.models.company import Company


class Seniority(models.TextChoices):
    C_LEVEL = "C_LEVEL"
    VP = "VP"
    DIRECTOR = "DIRECTOR"
    MANAGER = "MANAGER"
    OTHER = "OTHER"


class Department(models.TextChoices):
    EXECUTIVE = "EXECUTIVE"
    PROCUREMENT = "PROCUREMENT"
    SOURCING = "SOURCING"
    PRODUCT = "PRODUCT"
    CATEGORY = "CATEGORY"
    QUALITY = "QUALITY"
    OTHER = "OTHER"


class BuyingRole(models.TextChoices):
    ECONOMIC_BUYER = "ECONOMIC_BUYER"
    PROCUREMENT_BUYER = "PROCUREMENT_BUYER"
    CATEGORY_BUYER = "CATEGORY_BUYER"
    TECHNICAL_INFLUENCER = "TECHNICAL_INFLUENCER"
    FINAL_APPROVER = "FINAL_APPROVER"
    EXECUTIVE = "EXECUTIVE"
    OTHER = "OTHER"


class InfluenceLevel(models.TextChoices):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class DataOrigin(models.TextChoices):
    USER_ENTERED = "USER_ENTERED"
    APOLLO = "APOLLO"
    PUBLIC_WEB = "PUBLIC_WEB"


class Contact(EvidenceBackedModel, TimestampedModel, SoftDeleteModel):
    """A person at a company. Personal data: name, email and phone never go into logs or activity-log details."""

    contact_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="contacts", verbose_name="Company")
    full_name = models.CharField(max_length=255, verbose_name="Full name")
    job_title = models.CharField(max_length=255, null=True, blank=True, verbose_name="Job title")
    seniority = models.CharField(max_length=10, choices=Seniority.choices, null=True, blank=True, verbose_name="Seniority")
    department = models.CharField(max_length=15, choices=Department.choices, null=True, blank=True, verbose_name="Department")
    buying_role = models.CharField(max_length=25, choices=BuyingRole.choices, null=True, blank=True, verbose_name="Buying role")
    influence_level = models.CharField(max_length=10, choices=InfluenceLevel.choices, null=True, blank=True, verbose_name="Influence level")
    email = models.EmailField(max_length=254, null=True, blank=True, verbose_name="Email")
    phone = models.CharField(max_length=50, null=True, blank=True, verbose_name="Phone")
    linkedin_url = models.URLField(max_length=500, null=True, blank=True, verbose_name="LinkedIn URL")
    preferred_channel = models.CharField(max_length=10, choices=Channel.choices, null=True, blank=True, verbose_name="Preferred channel")
    data_origin = models.CharField(
        max_length=15, choices=DataOrigin.choices, default=DataOrigin.USER_ENTERED, verbose_name="Data origin"
    )
    external_ref = models.CharField(max_length=255, null=True, blank=True, verbose_name="External reference")
    do_not_contact = models.BooleanField(default=False, verbose_name="Do not contact")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_contacts",
        editable=False, verbose_name="Created by",
    )

    UPDATABLE = {
        "full_name", "job_title", "seniority", "department", "buying_role", "influence_level", "email", "phone",
        "linkedin_url", "preferred_channel", "do_not_contact", "external_ref",
    }
    FILTERABLE = {"company_id", "seniority", "department", "buying_role", "influence_level", "preferred_channel",
                  "data_origin", "do_not_contact", "is_active", "created_by_id"}

    class Meta(EvidenceBackedModel.Meta):
        db_table = "contact"
        ordering = ["full_name", "contact_id"]
        indexes = [
            models.Index(fields=["company", "is_active"], name="contact_company_active"),
            models.Index(fields=["external_ref"], name="contact_external_ref"),
        ]
        constraints = [
            *EvidenceBackedModel.Meta.constraints,
            # A deactivated contact must not block adding the same address again; addresses differ only by case.
            models.UniqueConstraint(
                Lower("email"), "company", name="contact_company_email_unique",
                condition=Q(email__isnull=False, is_active=True),
            ),
        ]

    def __str__(self) -> str:
        return self.full_name

    def save(self, *args, **kwargs) -> None:
        self.full_name = (self.full_name or "").strip()
        self.email = blank_to_none(normalize_email(self.email))
        for name in ("job_title", "phone", "linkedin_url", "external_ref"):
            setattr(self, name, blank_to_none(getattr(self, name)))
        # A person typing a contact in is a user-provided fact; imported and scraped rows start unverified.
        if (
            self._state.adding
            and self.data_origin == DataOrigin.USER_ENTERED
            and self.verification_status == VerificationStatus.UNVERIFIED
        ):
            self.verification_status = VerificationStatus.USER_PROVIDED
        super().save(*args, **kwargs)

    # ---- data access ----

    @staticmethod
    def create(company_id: int, full_name: str, created_by_id: int, data_origin: str = DataOrigin.USER_ENTERED, **optional) -> "Contact":
        if Company.get(company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        contact = Contact(company_id=company_id, full_name=full_name, created_by_id=created_by_id, data_origin=data_origin)
        apply_fields(contact, optional, Contact.UPDATABLE)
        contact._keep_do_not_contact()
        contact.save()
        return contact

    @staticmethod
    def update(contact_id: int, fields: dict) -> "Contact":
        """Changes only the given columns; a key set to None clears that column."""
        contact = Contact._get_active(contact_id)
        before = (contact.email, contact.phone)
        apply_fields(contact, fields, Contact.UPDATABLE)
        if "email" in fields:
            contact._keep_do_not_contact()
        contact.save()
        if contact.verification_status == VerificationStatus.VERIFIED and (contact.email, contact.phone) != before:
            # The evidence behind the badge described the old address or number.
            contact.verification_status = VerificationStatus.USER_PROVIDED
            contact.last_verified_at = None
            contact.save()
        return contact

    @staticmethod
    def mark_verified(contact_id: int, claims: list) -> "Contact":
        """VERIFIED rests on linked VERIFIED claims (`check_verified_has_evidence` refuses it otherwise)."""
        contact = Contact._get_active(contact_id)
        contact.evidence_claims.add(*claims)
        contact.verification_status = VerificationStatus.VERIFIED
        contact.last_verified_at = timezone.now()
        contact.save()
        return contact

    def _keep_do_not_contact(self) -> None:
        """Deleting a contact must not forget that this address asked not to be contacted."""
        email = normalize_email(self.email)
        if email and Contact.objects.filter(company_id=self.company_id, is_active=False, do_not_contact=True, email=email).exists():
            self.do_not_contact = True

    @staticmethod
    def remove(contact_id: int) -> None:
        contact = Contact._get_active(contact_id)
        contact.is_active = False
        contact.save()

    @staticmethod
    def get(contact_id: int, values: list[str]) -> dict | None:
        return Contact.objects.filter(contact_id=contact_id, is_active=True, company__is_active=True).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        company_id: int | None = None,
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        named_filters: dict | None = None,
    ) -> list[dict]:
        filters = validated_filter(filter_key, filter_value, Contact.FILTERABLE, Contact)
        filters.update(validated_named_filters(named_filters, Contact.FILTERABLE))
        filters.setdefault("is_active", True)
        filters["company__is_active"] = True  # a deactivated company takes its contacts out of every list
        if company_id is not None:
            filters["company_id"] = company_id
        contacts = Contact.objects.filter(**filters)
        if from_date:
            contacts = contacts.filter(created_at__gte=from_date)
        if to_date:
            contacts = contacts.filter(created_at__lte=to_date)
        if search_key:
            contacts = contacts.filter(full_name__icontains=search_key.strip())
        order = case_insensitive(validated_ordering(Contact, ordering), {"full_name"})
        return list(contacts.order_by(*order).values(*values))

    @staticmethod
    def email_in_use(company_id: int, email: str | None, exclude_id: int | None = None) -> bool:
        """True when another active contact of this company already has the address (any letter case)."""
        normalized = normalize_email(email)
        if not normalized:
            return False
        others = Contact.objects.filter(company_id=company_id, is_active=True, email=normalized)
        if exclude_id is not None:
            others = others.exclude(pk=exclude_id)
        return others.exists()

    @staticmethod
    def _get_active(contact_id: int) -> "Contact":
        contact = Contact.objects.filter(contact_id=contact_id, is_active=True, company__is_active=True).first()
        if contact is None:
            raise NotFoundError("Contact not found")
        return contact
