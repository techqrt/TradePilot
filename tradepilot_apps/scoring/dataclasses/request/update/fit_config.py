from dataclasses import dataclass


@dataclass
class ActivateFitConfig:
    fit_config_id: int
    user_id: int | None = None
