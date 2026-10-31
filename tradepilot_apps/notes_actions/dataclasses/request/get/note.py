from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetNote(Get):
    note_id: int


@dataclass(kw_only=True)
class GetAllNotes(GetAll):
    company_id: int | None = None
    note_type: str | None = None
    verification_status: str | None = None
    contact_id: int | None = None
    action_id: int | None = None
    about_claim_id: int | None = None
    parent_note_id: int | None = None
    created_by_id: int | None = None
    top_level_only: bool = False

    @property
    def named_filters(self) -> dict:
        return {
            "company_id": self.company_id, "note_type": self.note_type, "verification_status": self.verification_status,
            "contact_id": self.contact_id, "action_id": self.action_id, "about_claim_id": self.about_claim_id,
            "parent_note_id": self.parent_note_id, "created_by_id": self.created_by_id,
        }
