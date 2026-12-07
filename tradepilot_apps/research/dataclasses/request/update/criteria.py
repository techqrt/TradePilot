from dataclasses import dataclass


@dataclass
class UpdateCriteria:
    criteria_id: int
    fields: dict
    user_id: int | None = None
