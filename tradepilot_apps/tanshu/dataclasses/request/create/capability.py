from dataclasses import dataclass, field


@dataclass
class CreateCapability:
    category: str
    product_name: str
    optional_fields: dict = field(default_factory=dict)
    user_id: int | None = None
