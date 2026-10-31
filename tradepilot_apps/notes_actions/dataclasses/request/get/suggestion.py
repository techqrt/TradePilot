from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetSuggestion(Get):
    suggestion_id: int


@dataclass(kw_only=True)
class GetAllSuggestions(GetAll):
    company_id: int | None = None
    contact_id: int | None = None
    state: str | None = None
    suggestion_type: str | None = None
    verification_status: str | None = None
    min_confidence: int | None = None

    @property
    def named_filters(self) -> dict:
        return {
            "company_id": self.company_id, "contact_id": self.contact_id, "state": self.state,
            "suggestion_type": self.suggestion_type, "verification_status": self.verification_status,
        }
