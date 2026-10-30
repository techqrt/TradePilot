from django.db import models

from tradepilot_apps.common.models import EvidenceBackedModel, TimestampedModel


class EventType(models.TextChoices):
    PRODUCT_LAUNCH = "PRODUCT_LAUNCH"
    EXPANSION = "EXPANSION"
    NEW_STORES = "NEW_STORES"
    ACQUISITION = "ACQUISITION"
    PARTNERSHIP = "PARTNERSHIP"
    HIRING = "HIRING"
    TRADE_FAIR = "TRADE_FAIR"
    FUNDING = "FUNDING"
    LEADERSHIP_CHANGE = "LEADERSHIP_CHANGE"
    SOURCING_CHANGE = "SOURCING_CHANGE"
    OTHER = "OTHER"


class BusinessEvent(EvidenceBackedModel, TimestampedModel):
    """Something that happened at a company. Feeds "when to contact" and the growth / trigger dimension.
    A buying trigger is a flag on the event, not a prediction."""

    event_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="business_events", verbose_name="Company")
    event_type = models.CharField(max_length=20, choices=EventType.choices, verbose_name="Event type")
    title = models.CharField(max_length=255, verbose_name="Title")
    description = models.TextField(blank=True, default="", verbose_name="Description")
    event_date = models.DateField(null=True, blank=True, verbose_name="Event date")
    is_buying_trigger = models.BooleanField(default=False, verbose_name="Is a buying trigger")

    class Meta(EvidenceBackedModel.Meta):
        db_table = "business_event"
        ordering = ["-event_date", "-event_id"]
        indexes = [models.Index(fields=["company", "event_date"], name="business_event_company_date")]

    def __str__(self) -> str:
        return f"{self.event_type}: {self.title}"

    def save(self, *args, **kwargs) -> None:
        self.title = (self.title or "").strip()
        super().save(*args, **kwargs)
