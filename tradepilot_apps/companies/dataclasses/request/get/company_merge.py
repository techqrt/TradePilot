from dataclasses import dataclass


@dataclass(kw_only=True)
class PreviewMerge:
    survivor_id: int
    duplicate_id: int
    user_id: int | None = None
    present_url: str | None = None
