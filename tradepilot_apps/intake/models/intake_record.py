from django.conf import settings
from django.db import models
from django.db.models import Q

from tradepilot_apps.common.models import TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none
from tradepilot_apps.intake.validators import validate_upload


class InputType(models.TextChoices):
    COMPANY_NAME = "COMPANY_NAME"
    BRAND_NAME = "BRAND_NAME"
    WEBSITE = "WEBSITE"
    EMAIL_ADDRESS = "EMAIL_ADDRESS"
    CONTACT_PERSON = "CONTACT_PERSON"
    SALES_NOTES = "SALES_NOTES"
    ENQUIRY = "ENQUIRY"
    EMAIL_THREAD = "EMAIL_THREAD"
    WHATSAPP_THREAD = "WHATSAPP_THREAD"
    MEETING_NOTES = "MEETING_NOTES"
    BUSINESS_CARD_IMAGE = "BUSINESS_CARD_IMAGE"
    PDF_DOCUMENT = "PDF_DOCUMENT"
    CRM_HISTORY = "CRM_HISTORY"
    IMPORT_ROW = "IMPORT_ROW"


class ExtractionStatus(models.TextChoices):
    PENDING = "PENDING"
    DONE = "DONE"
    FAILED = "FAILED"


class IntakeRecord(TimestampedModel):
    """What a person gave us, kept exactly as given, so user-provided data stays distinguishable from
    discovered data. Extraction results go in `extracted`; the raw input is never rewritten."""

    intake_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey(
        "companies.Company", null=True, blank=True, on_delete=models.PROTECT, related_name="intake_records",
        verbose_name="Company",
    )
    batch = models.ForeignKey(
        "intake.ImportBatch", null=True, blank=True, on_delete=models.PROTECT, related_name="records",
        verbose_name="Import batch",
    )
    input_type = models.CharField(max_length=20, choices=InputType.choices, verbose_name="Input type")
    raw_text = models.TextField(null=True, blank=True, verbose_name="Raw text")
    file = models.FileField(upload_to="intake/%Y/%m/", null=True, blank=True, validators=[validate_upload], verbose_name="File")
    extracted = models.JSONField(null=True, blank=True, verbose_name="Extracted data")
    extraction_status = models.CharField(
        max_length=10, choices=ExtractionStatus.choices, default=ExtractionStatus.PENDING, verbose_name="Extraction status"
    )
    research_objective = models.TextField(null=True, blank=True, verbose_name="Research objective")
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="intake_records", editable=False,
        verbose_name="Submitted by",
    )

    class Meta:
        db_table = "intake_record"
        ordering = ["-created_at", "-intake_id"]
        indexes = [
            models.Index(fields=["company"], name="intake_record_company"),
            models.Index(fields=["batch"], name="intake_record_batch"),
            models.Index(fields=["extraction_status"], name="intake_record_extraction"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(raw_text__isnull=False) | (Q(file__isnull=False) & ~Q(file="")),
                name="intake_record_has_input",
            )
        ]

    def __str__(self) -> str:
        return f"{self.input_type} #{self.pk}"

    def save(self, *args, **kwargs) -> None:
        # Raw input is stored as given; only "nothing" is normalized to NULL.
        self.raw_text = self.raw_text if self.raw_text and self.raw_text.strip() else None
        if not self.file:
            self.file = None
        self.research_objective = blank_to_none(self.research_objective)
        super().save(*args, **kwargs)
