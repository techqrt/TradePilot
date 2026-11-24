from dataclasses import dataclass


@dataclass
class CancelRun:
    run_id: int
    user_id: int | None = None
