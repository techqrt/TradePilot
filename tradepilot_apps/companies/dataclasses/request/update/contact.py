from dataclasses import dataclass
from datetime import datetime


@dataclass
class UpdateContact:
    contact_id: int
    fields: dict  # only the columns the client sent; a value of None clears that column
    expected_updated_at: datetime | None = None  # the `updatedAt` the caller read
    user_id: int | None = None
