from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetClaim(Get):
    claim_id: int
    include_restricted: bool = False


@dataclass(kw_only=True)
class GetAllClaims(GetAll):
    company_id: int | None = None
    field_key: str | None = None
    verification_status: str | None = None
    conflict_set_id: int | None = None
    source_type: str | None = None
    current_only: bool = False
    include_restricted: bool = False

    @property
    def named_filters(self) -> dict:
        return {
            "company_id": self.company_id, "field_definition__field_key": self.field_key,
            "verification_status": self.verification_status, "conflict_set_id": self.conflict_set_id,
            "source_type": self.source_type,
        }
