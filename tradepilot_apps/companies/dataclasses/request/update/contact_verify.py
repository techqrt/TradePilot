from dataclasses import dataclass


@dataclass
class VerifyContact:
    contact_id: int
    user_id: int | None = None
