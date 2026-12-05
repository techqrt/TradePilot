from dataclasses import dataclass, field


@dataclass(kw_only=True)
class UpdateImportMapping:
    batch_id: int
    mapping: dict
    user_id: int | None = None
    present_url: str | None = None


@dataclass(kw_only=True)
class RunImport:
    batch_id: int
    include_duplicate_rows: list[int] = field(default_factory=list)
    user_id: int | None = None
    present_url: str | None = None
