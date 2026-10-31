from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetContact(Get):
    contact_id: int


@dataclass(kw_only=True)
class GetAllContacts(GetAll):
    company_id: int | None = None
