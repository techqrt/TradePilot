from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass
class GetConfig:
    config_id: int
    user_id: int | None = None


@dataclass(kw_only=True)
class GetAllConfigs(GetAll):
    status: str | None = None

    @property
    def named_filters(self) -> dict:
        return {"status": self.status}


@dataclass
class GetScore:
    score_id: int
    user_id: int | None = None


@dataclass(kw_only=True)
class GetAllScores(GetAll):
    company_id: int | None = None
    config_id: int | None = None
    priority_tier: str | None = None
    scored_by_type: str | None = None

    @property
    def named_filters(self) -> dict:
        return {"company_id": self.company_id, "config_id": self.config_id,
                "priority_tier": self.priority_tier, "scored_by_type": self.scored_by_type}
