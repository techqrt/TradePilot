from tradepilot_apps.common.mapper import ColumnMapper


class NoteUtils(ColumnMapper):
    """The note body is personal data: it is returned to signed-in users, and never goes to logs."""

    mapped_columns_name = {
        "note_id": "noteId",
        "company_id": "companyId",
        "company__display_name": "companyName",
        "contact_id": "contactId",
        "contact__full_name": "contactName",
        "action_id": "actionId",
        "about_claim_id": "aboutClaimId",
        "parent_note_id": "parentNoteId",
        "note_type": "noteType",
        "content": "content",
        "verification_status": "verificationStatus",
        "created_by_id": "createdById",
        "created_by__name": "createdByName",
        "reply_count": "replyCount",
        "evidence_claim_count": "evidenceClaimCount",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }
