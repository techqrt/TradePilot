from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass
class CreateAction:
    company_id: int
    action_type: str
    title: str | None = None
    status: str = "DRAFT"
    contact_id: int | None = None
    channel: str | None = None
    subject: str | None = field(default=None, repr=False)  # these four can hold personal data
    message: str | None = field(default=None, repr=False)
    outcome_note: str | None = field(default=None, repr=False)
    priority: str | None = None
    due_at: datetime | None = None
    assigned_to_id: int | None = None
    outcome: str | None = None
    response_sentiment: str | None = None
    quotation_value: Decimal | None = None
    quotation_currency: str | None = None
    completed_at: datetime | None = None
    user_id: int | None = None

    OPTIONAL = ("contact_id", "channel", "subject", "message", "priority", "due_at", "assigned_to_id", "response_sentiment",
                "outcome_note", "quotation_value", "quotation_currency", "outcome")

    @property
    def optional_fields(self) -> dict:
        """Only what the client sent; a null on create means the same as leaving it out."""
        return {name: getattr(self, name) for name in self.OPTIONAL if getattr(self, name) is not None}
