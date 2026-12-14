from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass
class GetFitConfig:
    fit_config_id: int | None = None
    user_id: int | None = None


@dataclass(kw_only=True)
class GetAllFitScores(GetAll):
    company_id: int | None = None
    fit_config_id: int | None = None

    @property
    def named_filters(self) -> dict:
        return {"company_id": self.company_id, "fit_config_id": self.fit_config_id}
