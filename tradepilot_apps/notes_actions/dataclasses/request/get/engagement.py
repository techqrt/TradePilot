from dataclasses import dataclass


@dataclass
class GetEngagement:
    company_id: int
    present_url: str | None = None
    user_id: int | None = None
