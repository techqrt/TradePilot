from dataclasses import dataclass, field


@dataclass
class CreateCriteria:
    name: str
    questions: list
    sources: list
    optional_fields: dict = field(default_factory=dict)
    user_id: int | None = None
