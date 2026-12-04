from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetCapability(Get):
    capability_id: int


@dataclass(kw_only=True)
class GetAllCapabilities(GetAll):
    category: str | None = None

    @property
    def named_filters(self) -> dict:
        return {"category": self.category}


@dataclass(kw_only=True)
class GetProfile(Get):
    pass
