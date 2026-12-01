from dataclasses import dataclass


@dataclass
class ActivateConfig:
    config_id: int
    user_id: int | None = None
