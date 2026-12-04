from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetAllQueue(GetAll):
    state: str | None = None
    category: str = ""
    country_code: str | None = None
    owner_id: int | None = None

    @property
    def named_filters(self) -> dict:
        return {"country_code": self.country_code, "owner_id": self.owner_id}


@dataclass(kw_only=True)
class GetQueueSummary(Get):
    search_key: str = ""
    category: str = ""
    country_code: str | None = None
    owner_id: int | None = None

    @property
    def named_filters(self) -> dict:
        return {"country_code": self.country_code, "owner_id": self.owner_id}
