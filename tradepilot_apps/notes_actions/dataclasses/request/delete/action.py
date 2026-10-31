from dataclasses import dataclass


@dataclass
class DeleteAction:
    action_id: int
    user_id: int | None = None
