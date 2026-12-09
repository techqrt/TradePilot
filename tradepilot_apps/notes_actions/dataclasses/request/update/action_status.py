from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class UpdateActionStatus:
    action_id: int
    status: str
    outcome: str | None = None
    outcome_note: str | None = field(default=None, repr=False)
    response_sentiment: str | None = None
    assigned_to_id: int | None = None
    due_at: datetime | None = None
    expected_updated_at: datetime | None = None  # the `updatedAt` the caller read
    user_id: int | None = None
