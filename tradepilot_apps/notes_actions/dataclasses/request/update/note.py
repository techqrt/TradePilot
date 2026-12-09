from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class UpdateNote:
    note_id: int
    fields: dict = field(repr=False)  # only what the client sent; a value of None clears that column
    evidence_claim_ids: list[int] | None = None  # when sent, replaces the linked claims
    expected_updated_at: datetime | None = None  # the `updatedAt` the caller read
    user_id: int | None = None
