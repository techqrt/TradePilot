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
        "closed_by_id": "closedById",
        "closed_by__name": "closedByName",
        "sent_at": "sentAt",
        "origin": "origin",
        "source_suggestion_id": "sourceSuggestionId",
        "created_by_id": "createdById",
        "created_by__name": "createdByName",
        "is_overdue": "isOverdue",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }


class SuggestionUtils(ColumnMapper):
    """A suggestion is a recommendation, never confirmed buyer intent. `evidenceSourceCategoryCount` is the number of
    distinct source types among the claims it cites (the handover wants business-model conclusions backed by at least
    three where available). The dedupe key is internal and is not returned."""

    mapped_columns_name = {
        "suggestion_id": "suggestionId",
        "company_id": "companyId",
        "company__display_name": "companyName",
        "contact_id": "contactId",
        "contact__full_name": "contactName",
        "suggestion_type": "suggestionType",
        "title": "title",
        "body": "body",
        "rationale": "rationale",
        "missing_information": "missingInformation",
        "suggested_window": "suggestedWindow",
        "priority_hint": "priorityHint",
        "verification_status": "verificationStatus",
        "confidence": "confidence",
        "generated_by": "generatedBy",
        "research_run_id": "researchRunId",
        "generated_at": "generatedAt",
        "state": "state",
        "decided_by_id": "decidedById",
        "decided_by__name": "decidedByName",
        "decided_at": "decidedAt",
        "decision_reason": "decisionReason",
        "override_reason": "overrideReason",
        "accepted_action__action_id": "acceptedActionId",
        "evidence_claim_count": "evidenceClaimCount",
        "source_category_count": "evidenceSourceCategoryCount",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }
