from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SuggestionDraft:
    """What a source proposes. A draft is not a suggestion yet: `SuggestionIntake` decides what is stored.

    `override_reason` is for the one case where a caller knowingly wants a recommendation stored for a company whose
    identity is not confirmed; it must say why, and it is kept with the suggestion."""

    company_id: int
    suggestion_type: str
    title: str
    rationale: str
    dedupe_key: str
    generated_by: str
    body: str = ""
    contact_id: int | None = None
    evidence_claim_ids: tuple[int, ...] = field(default_factory=tuple)
    confidence: int | None = None
    missing_information: str = ""
    suggested_window: str | None = None
    priority_hint: str | None = None
    research_run_id: int | None = None
    override_reason: str | None = None


class SuggestionSource(ABC):
    """Anything that proposes follow-ups: a rule set, a model, a person-written template. The suggestion flow depends
    on this interface only, so a source can be replaced without touching it. A source never writes to the database; it
    returns drafts, and `SuggestionIntake` is the only code that stores suggestions."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Who is responsible for the proposals (stored as `generated_by` when a draft leaves it blank)."""

    @abstractmethod
    def suggest(self, company_id: int) -> list[SuggestionDraft]:
        """Drafts for one company."""
