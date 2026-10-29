from dataclasses import dataclass
from datetime import datetime

from tradepilot.config import configurations


@dataclass
class GetAll:
    values: str = ""
    page_num: int = 1
    limit: int = configurations.pagination_count
    sort_by: str = ""
    sort_order: str = "asc"
    filter_key: str = ""
    filter_value: str = ""
    search_key: str = ""
    from_date: datetime | None = None
    to_date: datetime | None = None
    present_url: str | None = None
    user_id: int | None = None

    @property
    def values_list(self) -> list[str]:
        return [value for value in self.values.split(",") if value]

    @property
    def is_descending(self) -> bool:
        return self.sort_order == "desc"
