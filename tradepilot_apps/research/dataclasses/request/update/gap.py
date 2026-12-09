from dataclasses import dataclass, field


@dataclass
class CloseGap:
    gap_id: int
    status: str
    note: str = field(repr=False)
    user_id: int | None = None
