from dataclasses import dataclass
from datetime import datetime


@dataclass
class SendAction:
    action_id: int
    expected_updated_at: datetime | None = None  # the `updatedAt` the caller read
    user_id: int | None = None
