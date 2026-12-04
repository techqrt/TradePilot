from dataclasses import dataclass


@dataclass
class UpdateCapability:
    capability_id: int
    fields: dict
    user_id: int | None = None


@dataclass
class UpdateProfile:
    fields: dict
    user_id: int | None = None
