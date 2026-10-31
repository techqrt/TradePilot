from dataclasses import dataclass, field


@dataclass
class UpdateNote:
    note_id: int
    fields: dict = field(repr=False)  # only what the client sent; a value of None clears that column
    evidence_claim_ids: list[int] | None = None  # when sent, replaces the linked claims
    user_id: int | None = None
