from rest_framework import serializers

from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.notes_actions.models.action import Action, ActionStatus, ActionType
from tradepilot_apps.notes_actions.models.note import Note, NoteType

# API name -> dictionary key (the 20 `internal.*` DERIVED fields), in the order the prompt lists them.
FIELD_KEYS = {
    "firstOutreachDate": "internal.first_outreach_date",
    "lastContactDate": "internal.last_contact_date",
    "lastContactChannel": "internal.last_contact_channel",
    "outreachAttempts": "internal.outreach_attempts",
    "responseStatus": "internal.response_status",
    "responseSentiment": "internal.response_sentiment",
    "emailStatus": "internal.email_status",
    "linkedinStatus": "internal.linkedin_status",
    "whatsappStatus": "internal.whatsapp_status",
    "meetingStatus": "internal.meeting_status",
    "meetingDate": "internal.meeting_date",
    "requirementReceived": "internal.requirement_received",
    "sampleRequested": "internal.sample_requested",
    "sampleSent": "internal.sample_sent",
    "sampleFeedback": "internal.sample_feedback",
    "quotationSent": "internal.quotation_sent",
    "quotationValue": "internal.quotation_value",
    "objection": "internal.objection",
    "nextFollowUpDate": "internal.next_follow_up_date",
    "nextAction": "internal.next_action",
}
ACTION_COLUMNS = ["action_id", "action_type", "channel", "status", "outcome", "response_sentiment", "due_at", "completed_at",
                  "title", "quotation_value", "quotation_currency"]
NOTE_COLUMNS = ["note_id", "note_type", "content", "created_at"]
NO_TOUCHPOINT = (None, "NOT_APPLICABLE")  # an outcome that says nobody was reached
_DATETIME = serializers.DateTimeField()


class EngagementSummary:
    """What has happened with a company, worked out on every read from its actions and notes. Nothing here is stored
    and nothing can be written: these dictionary fields are `DERIVED`, so there is no second source of truth.

    Each value comes with the ids of the actions and notes it was worked out from, so a person can see why."""

    @staticmethod
    def for_company(company_id: int) -> dict:
        company = Company.get(company_id, ["company_id", "display_name"])
        if company is None:
            raise NotFoundError("Company not found")
        actions = list(Action._visible().filter(company_id=company_id).values(*ACTION_COLUMNS))
        notes = list(Note._visible().filter(
            company_id=company_id, note_type__in=[NoteType.REQUIREMENT, NoteType.OBJECTION, NoteType.SAMPLE_FEEDBACK],
        ).values(*NOTE_COLUMNS))
        approved = FieldDefinition.approved_keys(list(FIELD_KEYS.values()))
        values = EngagementSummary.compute(actions, notes)
        return {
            "companyId": company["company_id"], "companyName": company["display_name"],
            "fields": {
                name: {"fieldKey": FIELD_KEYS[name] if FIELD_KEYS[name] in approved else None, **values[name]}
                for name in FIELD_KEYS
            },
        }

    @staticmethod
    def compute(actions: list[dict], notes: list[dict]) -> dict[str, dict]:
        """Pure: rows in, `{name: {value, sourceActionIds, sourceNoteIds}}` out."""
        done = [a for a in actions if a["status"] == ActionStatus.DONE]
        touchpoints = sorted((a for a in done if a["channel"]), key=EngagementSummary._by_completion)
        answered = [a for a in touchpoints if a["outcome"] not in NO_TOUCHPOINT]
        first, last = (touchpoints[0], touchpoints[-1]) if touchpoints else (None, None)
        latest_answer = answered[-1] if answered else None

        def by_channel(channel: str) -> dict | None:
            matching = [a for a in answered if a["channel"] == channel]
            return matching[-1] if matching else None

        samples_sent = [a for a in done if a["action_type"] == ActionType.SEND_SAMPLE]
        sample_asked = [a for a in done if a["outcome"] == "REQUESTED_SAMPLE"]
        quotes_sent = [a for a in done if a["action_type"] == ActionType.SEND_QUOTATION]
        priced = [a for a in quotes_sent if a["quotation_value"] is not None]
        latest_quote = max(priced, key=EngagementSummary._by_completion) if priced else None
        meeting = EngagementSummary._latest_meeting(actions)
        upcoming = min((a for a in actions if a["status"] in ("OPEN", "IN_PROGRESS") and a["due_at"]), key=lambda a: (a["due_at"], a["action_id"]), default=None)

        return {
            "firstOutreachDate": EngagementSummary._from(first, EngagementSummary._date(first, "completed_at")),
            "lastContactDate": EngagementSummary._from(last, EngagementSummary._date(last, "completed_at")),
            "lastContactChannel": EngagementSummary._from(last, last["channel"] if last else None),
            "outreachAttempts": EngagementSummary._many(touchpoints, len(touchpoints)),
            "responseStatus": EngagementSummary._from(latest_answer, latest_answer["outcome"] if latest_answer else None),
            "responseSentiment": EngagementSummary._from(latest_answer, latest_answer["response_sentiment"] if latest_answer else None),
            "emailStatus": EngagementSummary._channel_status(by_channel("EMAIL")),
            "linkedinStatus": EngagementSummary._channel_status(by_channel("LINKEDIN")),
            "whatsappStatus": EngagementSummary._channel_status(by_channel("WHATSAPP")),
            "meetingStatus": EngagementSummary._from(meeting[0] if meeting else None, meeting[0]["status"] if meeting else None),
            "meetingDate": EngagementSummary._from(meeting[0] if meeting else None, EngagementSummary._iso(meeting[1]) if meeting else None),
            "requirementReceived": EngagementSummary._latest_note(notes, NoteType.REQUIREMENT),
            "sampleRequested": EngagementSummary._many(sorted(sample_asked + [a for a in samples_sent if a not in sample_asked], key=lambda a: a["action_id"]), bool(sample_asked or samples_sent)),
            "sampleSent": EngagementSummary._many(samples_sent, bool(samples_sent)),
            "sampleFeedback": EngagementSummary._latest_note(notes, NoteType.SAMPLE_FEEDBACK),
            "quotationSent": EngagementSummary._many(quotes_sent, bool(quotes_sent)),
            "quotationValue": EngagementSummary._from(latest_quote, {"amount": str(latest_quote["quotation_value"]), "currency": latest_quote["quotation_currency"]} if latest_quote else None),
            "objection": EngagementSummary._latest_note(notes, NoteType.OBJECTION),
            "nextFollowUpDate": EngagementSummary._from(upcoming, EngagementSummary._iso(upcoming["due_at"]) if upcoming else None),
            "nextAction": EngagementSummary._from(upcoming, upcoming["title"] if upcoming else None),
        }

    # ---- helpers ----

    @staticmethod
    def _by_completion(action: dict) -> tuple:
        return (action["completed_at"], action["action_id"])

    @staticmethod
    def _iso(moment) -> str | None:
        return _DATETIME.to_representation(moment) if moment is not None else None

    @staticmethod
    def _date(action: dict | None, column: str) -> str | None:
        return EngagementSummary._iso(action[column]) if action else None

    @staticmethod
    def _from(action: dict | None, value) -> dict:
        return {"value": value, "sourceActionIds": [action["action_id"]] if action else [], "sourceNoteIds": []}

    @staticmethod
    def _many(actions: list[dict], value) -> dict:
        return {"value": value, "sourceActionIds": [a["action_id"] for a in actions], "sourceNoteIds": []}

    @staticmethod
    def _channel_status(action: dict | None) -> dict:
        return EngagementSummary._from(action, action["outcome"] if action else None)

    @staticmethod
    def _latest_note(notes: list[dict], note_type: str) -> dict:
        matching = [n for n in notes if n["note_type"] == note_type]
        latest = max(matching, key=lambda n: (n["created_at"], n["note_id"]), default=None)
        return {"value": latest["content"] if latest else None, "sourceActionIds": [], "sourceNoteIds": [latest["note_id"]] if latest else []}

    @staticmethod
    def _latest_meeting(actions: list[dict]):
        """The meeting that matters most recently: by its date (when it was held, or when it is due). Drafts and cancelled
        meetings do not count."""
        dated = []
        for action in actions:
            if action["action_type"] == ActionType.MEETING and action["status"] in ("OPEN", "IN_PROGRESS", "DONE"):
                moment = action["completed_at"] if action["status"] == ActionStatus.DONE else action["due_at"]
                if moment is not None:
                    dated.append((moment, action["action_id"], action))
        if not dated:
            return None
        moment, _, action = max(dated, key=lambda item: (item[0], item[1]))
        return action, moment
