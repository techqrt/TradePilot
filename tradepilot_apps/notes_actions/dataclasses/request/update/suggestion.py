from dataclasses import dataclass, field


@dataclass
class AcceptSuggestion:
    suggestion_id: int
    overrides: dict = field(default_factory=dict, repr=False)  # assigned_to_id, due_at, priority, title, message
    user_id: int | None = None


@dataclass
class DismissSuggestion:
    suggestion_id: int
    decision_reason: str = field(repr=False)
    user_id: int | None = None
