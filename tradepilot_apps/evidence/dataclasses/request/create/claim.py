from dataclasses import dataclass, field
from typing import Any


@dataclass
class CreateClaim:
    company_id: int
    field_key: str
    value: Any = field(repr=False)  # business data, kept out of tracebacks and debug prints
    note: str = field(default="", repr=False)
    user_id: int | None = None
