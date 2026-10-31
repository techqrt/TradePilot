from dataclasses import dataclass


@dataclass
class GetProfile:
    company_id: int
    present_url: str | None = None
    user_id: int | None = None
