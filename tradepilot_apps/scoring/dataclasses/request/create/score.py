from dataclasses import dataclass


@dataclass
class CreateScore:
    company_id: int
    user_id: int | None = None
