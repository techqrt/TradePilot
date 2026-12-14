from dataclasses import dataclass


@dataclass
class CreateFitScore:
    company_id: int
    user_id: int | None = None
