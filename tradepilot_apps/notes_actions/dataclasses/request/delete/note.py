from dataclasses import dataclass


@dataclass
class DeleteNote:
    note_id: int
    user_id: int | None = None
