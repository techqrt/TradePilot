from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetField(Get):
    field_definition_id: int | None = None
    field_key: str | None = None


@dataclass(kw_only=True)
class GetAllFields(GetAll):
    module: str | None = None
    owner_type: str | None = None
    dictionary_status: str | None = None

    @property
    def named_filters(self) -> dict:
        return {"module": self.module, "owner_type": self.owner_type, "dictionary_status": self.dictionary_status}
