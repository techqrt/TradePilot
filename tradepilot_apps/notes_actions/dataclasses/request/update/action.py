from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class UpdateAction:
    action_id: int
    fields: dict = field(repr=False)  # only what the client sent; a value of None clears that column
    expected_updated_at: datetime | None = None  # the `updatedAt` the caller read
    user_id: int | None = None
