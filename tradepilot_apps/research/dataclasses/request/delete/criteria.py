from dataclasses import dataclass


@dataclass
class DeleteCriteria:
    criteria_id: int
    user_id: int | None = None
