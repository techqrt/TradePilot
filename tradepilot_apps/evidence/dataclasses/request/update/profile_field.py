from dataclasses import dataclass, field
from typing import Any


@dataclass
class UpdateProfileField:
    company_id: int
    field_key: str
    value: Any = field(repr=False)  # the value is business data, kept out of tracebacks and debug prints
    user_id: int | None = None


@dataclass
class ClearProfileField:
    company_id: int
    field_key: str
    user_id: int | None = None
