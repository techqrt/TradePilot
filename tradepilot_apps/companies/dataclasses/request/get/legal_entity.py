from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get


@dataclass(kw_only=True)
class GetCompanyLegalEntities(Get):
    company_id: int


@dataclass(kw_only=True)
class GetRegistryData(Get):
    company_id: int
    legal_entity_id: int
    dataset: str
    page: int = 1
