from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetCriteria(Get):
    criteria_id: int


@dataclass(kw_only=True)
class GetCriteriaOptions(Get):
    pass


@dataclass(kw_only=True)
class GetAllCriteria(GetAll):
    depth: str | None = None
    recency: str | None = None
    created_by_id: int | None = None

    @property
    def named_filters(self) -> dict:
        return {"depth": self.depth, "recency": self.recency, "created_by_id": self.created_by_id}
