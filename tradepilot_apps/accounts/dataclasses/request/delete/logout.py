from dataclasses import dataclass, field


@dataclass
class Logout:
    refresh: str = field(repr=False)
    user_id: int | None = None
