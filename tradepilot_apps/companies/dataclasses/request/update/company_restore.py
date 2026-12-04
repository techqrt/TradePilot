from dataclasses import dataclass


@dataclass
class RestoreCompany:
    company_id: int
    user_id: int | None = None
