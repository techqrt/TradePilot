from dataclasses import dataclass


@dataclass
class GetCompanyOverview:
    company_id: int
    present_url: str | None = None
    user_id: int | None = None
