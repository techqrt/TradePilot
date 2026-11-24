from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass
class GetRun:
    run_id: int
    user_id: int | None = None


@dataclass(kw_only=True)
class GetAllRuns(GetAll):
    company_id: int | None = None
    status: str | None = None
    lane: str | None = None

    @property
    def named_filters(self) -> dict:
        return {"company_id": self.company_id, "status": self.status, "lane": self.lane}
