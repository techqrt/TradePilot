from dataclasses import dataclass


@dataclass
class ResolveConflict:
    conflict_id: int
    note: str
    claim_id: int | None = None
    accept_as_unresolved: bool = False
    user_id: int | None = None
