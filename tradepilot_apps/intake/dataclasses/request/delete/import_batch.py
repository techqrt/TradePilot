from dataclasses import dataclass


@dataclass(kw_only=True)
class DeleteImport:
    batch_id: int
    user_id: int | None = None
    present_url: str | None = None
