from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetAllGaps(GetAll):
    company_id: int | None = None
    status: str | None = None
    reason: str | None = None
    field_key: str | None = None

    @property
    def named_filters(self) -> dict:
        return {"company_id": self.company_id, "status": self.status, "reason": self.reason,
                "field_definition__field_key": self.field_key}
