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


class ActionUtils(ColumnMapper):
    """The message, subject and outcome note can hold personal data: returned to signed-in users, never logged."""

    mapped_columns_name = {
        "action_id": "actionId",
        "company_id": "companyId",
        "company__display_name": "companyName",
        "contact_id": "contactId",
        "contact__full_name": "contactName",
        "action_type": "actionType",
        "channel": "channel",
        "title": "title",
        "subject": "subject",
        "message": "message",
        "status": "status",
        "priority": "priority",
        "due_at": "dueAt",
        "assigned_to_id": "assignedToId",
        "assigned_to__name": "assignedToName",
        "outcome": "outcome",
        "response_sentiment": "responseSentiment",
        "outcome_note": "outcomeNote",
        "quotation_value": "quotationValue",
        "quotation_currency": "quotationCurrency",
        "completed_at": "completedAt",
        "origin": "origin",
        "source_suggestion_id": "sourceSuggestionId",
        "created_by_id": "createdById",
        "created_by__name": "createdByName",
        "is_overdue": "isOverdue",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }
