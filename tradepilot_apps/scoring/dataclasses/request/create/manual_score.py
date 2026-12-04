from dataclasses import dataclass, field


@dataclass
class CreateManualScore:
    company_id: int
    components: dict[str, tuple[int, str]] = field(repr=False)  # dimension -> (value, rationale); free text stays out of traces
    recommended_product: str | None = field(default=None, repr=False)
    recommended_next_action: str | None = None
    pitch_angle: str | None = field(default=None, repr=False)
    user_id: int | None = None
