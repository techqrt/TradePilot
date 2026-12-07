from dataclasses import dataclass, field


@dataclass
class CreateRun:
    company_id: int
    identity_override_reason: str | None = field(default=None, repr=False)
    criteria_id: int | None = None
    user_id: int | None = None
