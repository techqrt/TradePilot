from dataclasses import dataclass, field


@dataclass
class UpdateUser:
    target_user_id: int  # `user_id` is always the signed-in person, so the account being changed has its own name
    fields: dict = field(repr=False)
    user_id: int | None = None


@dataclass
class ResetPassword:
    target_user_id: int
    new_password: str = field(repr=False)
    user_id: int | None = None
