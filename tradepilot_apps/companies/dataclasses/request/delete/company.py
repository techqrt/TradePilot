from dataclasses import dataclass


@dataclass
class DeleteCompany:
    company_id: int
    user_id: int | None = None
