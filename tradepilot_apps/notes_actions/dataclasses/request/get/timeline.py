from dataclasses import dataclass
from datetime import datetime

from tradepilot.config import configurations


@dataclass
class GetTimeline:
    company_id: int | None = None
    contact_id: int | None = None
    kind: str | None = None
    from_date: datetime | None = None
    to_date: datetime | None = None
    sort_order: str = "desc"
    page_num: int = 1
    limit: int = configurations.pagination_count
    present_url: str | None = None
    user_id: int | None = None

    @property
    def is_descending(self) -> bool:
        return self.sort_order == "desc"
