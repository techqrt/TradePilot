from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetCompany(Get):
    company_id: int


@dataclass(kw_only=True)
class GetAllCompanies(GetAll):
    entity_kind: str | None = None
    country_code: str | None = None
    owner_id: int | None = None
    created_by_id: int | None = None

    @property
    def named_filters(self) -> dict:
        return {"entity_kind": self.entity_kind, "country_code": self.country_code, "owner_id": self.owner_id,
                "created_by_id": self.created_by_id}
