from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetContact(Get):
    contact_id: int


@dataclass(kw_only=True)
class GetAllContacts(GetAll):
    company_id: int | None = None
    seniority: str | None = None
    department: str | None = None
    buying_role: str | None = None
    influence_level: str | None = None
    preferred_channel: str | None = None
    data_origin: str | None = None
    do_not_contact: str | None = None  # "true" or "false"
    created_by_id: int | None = None

    @property
    def named_filters(self) -> dict:
        return {
            "seniority": self.seniority, "department": self.department, "buying_role": self.buying_role,
            "influence_level": self.influence_level, "preferred_channel": self.preferred_channel,
            "data_origin": self.data_origin, "created_by_id": self.created_by_id,
            "do_not_contact": None if self.do_not_contact is None else self.do_not_contact == "true",
        }
