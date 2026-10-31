from dataclasses import dataclass


@dataclass
class DeleteContact:
    contact_id: int
    user_id: int | None = None
