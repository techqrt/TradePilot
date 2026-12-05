from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetImport(Get):
    batch_id: int


@dataclass(kw_only=True)
class GetAllImports(GetAll):
    pass


@dataclass(kw_only=True)
class GetAllImportRows(GetAll):
    batch_id: int
    state: str | None = None
