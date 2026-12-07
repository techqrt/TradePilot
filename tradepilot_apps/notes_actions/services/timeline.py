import math
from datetime import datetime

from django.db.models import Case, Count, DateTimeField, F, Q, When

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import NotFoundError, ValidationErrors
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.notes_actions.models.action import Action, ActionStatus
from tradepilot_apps.notes_actions.models.action_suggestion import ActionSuggestion, SuggestionState
from tradepilot_apps.notes_actions.models.note import Note

NOTE, ACTION, SUGGESTION_DECISION = "NOTE", "ACTION", "SUGGESTION_DECISION"
KINDS = (NOTE, ACTION, SUGGESTION_DECISION)
KIND_RANK = {NOTE: 0, ACTION: 1, SUGGESTION_DECISION: 2}  # breaks ties between kinds the same way every time


class Timeline:
    """The history of a company or a contact: its notes, its actions and the decisions taken on suggestions, merged and
    in time order. Read-only.

    A note happens when it was written; an action when it was finished (DONE) or otherwise when it was created; a
    suggestion decision when it was made. Suggestions nobody has decided yet are not history and are not listed.

    Each source returns only the rows that can reach the requested page, and a count: the number of queries is the same
    for one row or a million, and a deep page costs the rows before it, not the whole history."""

    @staticmethod
    def page(
        *, company_id: int | None, contact_id: int | None, kind: str | None, from_date: datetime | None,
        to_date: datetime | None, descending: bool, page_num: int, limit: int,
    ) -> dict:
        scope = Timeline._scope(company_id, contact_id)
        window = page_num * limit
        order = "-" if descending else ""
        items: list[dict] = []
        total = 0
        for source in (kind,) if kind else KINDS:
            query = Timeline._SOURCES[source](scope, from_date, to_date)
            total += query.count()
            rows = query.values(*Timeline._COLUMNS[source]).order_by(f"{order}occurred_at", f"{order}pk")[:window]
            items += [Timeline._SHAPE[source](row) for row in rows]
        total_page = max(1, math.ceil(total / limit))
        if page_num > total_page:
            raise ValidationErrors([{"page_num": [Constants.page_num_exceeded]}])
        items.sort(key=lambda item: (item["occurredAt"], KIND_RANK[item["kind"]], item["id"]), reverse=descending)
        start = (page_num - 1) * limit
        return {"items": items[start:start + limit], "totalPage": total_page, "totalCount": total}

    # ---- scope ----

    @staticmethod
    def _scope(company_id: int | None, contact_id: int | None) -> dict:
        """The filters shared by the three sources. A company or contact that is missing or deactivated is a 404."""
        if company_id is None and contact_id is None:
            raise ValidationErrors([{"company_id": [Constants.timeline_needs_scope]}])
        scope: dict = {}
        if company_id is not None:
            if Company.get(company_id, ["company_id"]) is None:
                raise NotFoundError("Company not found")
            scope["company_id"] = company_id
        if contact_id is not None:
            contact = Contact.get(contact_id, ["company_id"])
            if contact is None:
                raise NotFoundError("Contact not found")
            if company_id is not None and contact["company_id"] != company_id:
                raise ValidationErrors([{"contact_id": [Constants.contact_not_in_company]}])
            scope["contact_id"] = contact_id
        return scope

    # ---- the three sources: a queryset with an `occurred_at` column ----

    @staticmethod
    def _notes(scope: dict, from_date, to_date):
        notes = Note.objects.filter(is_active=True, company__is_active=True, **scope).annotate(
            occurred_at=F("created_at"), reply_count=Count("replies", filter=Q(replies__is_active=True), distinct=True))
        return Timeline._within(notes, from_date, to_date)

    @staticmethod
    def _actions(scope: dict, from_date, to_date):
        moment = Case(When(status=ActionStatus.DONE, then=F("completed_at")), default=F("created_at"), output_field=DateTimeField())
        return Timeline._within(Action._visible().filter(**scope).annotate(occurred_at=moment), from_date, to_date)

    @staticmethod
    def _decisions(scope: dict, from_date, to_date):
        decided = ActionSuggestion.objects.filter(company__is_active=True, **scope).exclude(state=SuggestionState.SUGGESTED)
        return Timeline._within(decided.annotate(occurred_at=F("decided_at")), from_date, to_date)

    @staticmethod
    def _within(queryset, from_date, to_date):
        if from_date:
            queryset = queryset.filter(occurred_at__gte=from_date)
        if to_date:
            queryset = queryset.filter(occurred_at__lte=to_date)
        return queryset

    _SOURCES = {NOTE: _notes.__func__, ACTION: _actions.__func__, SUGGESTION_DECISION: _decisions.__func__}

    _COLUMNS = {
        NOTE: ["note_id", "occurred_at", "note_type", "content", "verification_status", "parent_note_id", "company_id", "contact_id",
               "contact__full_name", "created_by_id", "created_by__name", "updated_at", "reply_count"],
        ACTION: ["action_id", "occurred_at", "action_type", "channel", "title", "status", "priority", "outcome", "due_at", "is_overdue",
                 "company_id", "contact_id", "contact__full_name", "created_by_id", "created_by__name", "assigned_to__name", "closed_by__name",
                 "updated_at"],
        SUGGESTION_DECISION: ["suggestion_id", "occurred_at", "suggestion_type", "title", "state", "decision_reason", "company_id",
                              "contact_id", "contact__full_name", "decided_by_id", "decided_by__name", "accepted_action__action_id", "updated_at"],
    }

    @staticmethod
    def _blank() -> dict:
        names = ("updatedAt", "noteType", "content", "verificationStatus", "parentNoteId", "actionType", "channel", "status", "priority", "outcome",
                 "dueAt", "isOverdue", "assignedToName", "closedByName", "suggestionType", "state", "decisionReason", "acceptedActionId", "replyCount")
        return dict.fromkeys(names)

    @staticmethod
    def _note(row: dict) -> dict:
        return {**Timeline._blank(), "kind": NOTE, "id": row["note_id"], "occurredAt": row["occurred_at"], "title": row["note_type"],
                "companyId": row["company_id"], "contactId": row["contact_id"], "contactName": row["contact__full_name"],
                "actorId": row["created_by_id"], "actorName": row["created_by__name"], "noteType": row["note_type"], "content": row["content"],
                "verificationStatus": row["verification_status"], "parentNoteId": row["parent_note_id"],
                "updatedAt": row["updated_at"], "replyCount": row["reply_count"]}

    @staticmethod
    def _action(row: dict) -> dict:
        return {**Timeline._blank(), "kind": ACTION, "id": row["action_id"], "occurredAt": row["occurred_at"], "title": row["title"],
                "companyId": row["company_id"], "contactId": row["contact_id"], "contactName": row["contact__full_name"],
                "actorId": row["created_by_id"], "actorName": row["created_by__name"], "actionType": row["action_type"],
                "channel": row["channel"], "status": row["status"], "priority": row["priority"], "outcome": row["outcome"],
                "dueAt": row["due_at"], "isOverdue": row["is_overdue"], "assignedToName": row["assigned_to__name"],
                "closedByName": row["closed_by__name"], "updatedAt": row["updated_at"]}

    @staticmethod
    def _decision(row: dict) -> dict:
        return {**Timeline._blank(), "kind": SUGGESTION_DECISION, "id": row["suggestion_id"], "occurredAt": row["occurred_at"],
                "title": row["title"], "companyId": row["company_id"], "contactId": row["contact_id"], "contactName": row["contact__full_name"],
                "actorId": row["decided_by_id"], "actorName": row["decided_by__name"], "suggestionType": row["suggestion_type"],
                "state": row["state"], "decisionReason": row["decision_reason"], "acceptedActionId": row["accepted_action__action_id"],
                "updatedAt": row["updated_at"]}

    _SHAPE = {NOTE: _note.__func__, ACTION: _action.__func__, SUGGESTION_DECISION: _decision.__func__}
