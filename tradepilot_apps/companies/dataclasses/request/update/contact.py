from dataclasses import dataclass


@dataclass
class UpdateContact:
    contact_id: int
    fields: dict  # only the columns the client sent; a value of None clears that column
    user_id: int | None = None
