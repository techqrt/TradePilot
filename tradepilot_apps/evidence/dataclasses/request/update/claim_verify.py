from dataclasses import dataclass, field


@dataclass
class VerifyClaim:
    claim_id: int
    note: str = field(repr=False)
    user_id: int | None = None
