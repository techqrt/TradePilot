from dataclasses import dataclass, field


@dataclass
class UpdateAction:
    action_id: int
    fields: dict = field(repr=False)  # only what the client sent; a value of None clears that column
    user_id: int | None = None
