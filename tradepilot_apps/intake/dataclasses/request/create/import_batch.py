from dataclasses import dataclass, field
from typing import Any


@dataclass(kw_only=True)
class CreateImport:
    file: Any = field(repr=False)
    user_id: int | None = None
    present_url: str | None = None
