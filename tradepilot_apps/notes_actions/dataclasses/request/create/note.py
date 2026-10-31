from dataclasses import dataclass, field


@dataclass
class CreateNote:
    company_id: int
    content: str = field(repr=False)  # personal data: kept out of tracebacks and debug prints
    note_type: str | None = None
    contact_id: int | None = None
    action_id: int | None = None
    about_claim_id: int | None = None
    parent_note_id: int | None = None
    evidence_claim_ids: list[int] | None = None
    verification_status: str | None = None
    user_id: int | None = None

    @property
    def related(self) -> dict:
        names = ("contact_id", "action_id", "about_claim_id", "parent_note_id")
        return {name: getattr(self, name) for name in names if getattr(self, name) is not None}
