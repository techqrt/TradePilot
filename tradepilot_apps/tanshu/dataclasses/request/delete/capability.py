from dataclasses import dataclass


@dataclass
class DeleteCapability:
    capability_id: int
    user_id: int | None = None
