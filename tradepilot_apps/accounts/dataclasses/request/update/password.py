from dataclasses import dataclass, field


@dataclass
class ChangePassword:
    current_password: str = field(repr=False)
    new_password: str = field(repr=False)
    user_id: int | None = None
