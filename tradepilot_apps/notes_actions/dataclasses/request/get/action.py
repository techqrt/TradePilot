from dataclasses import dataclass
from datetime import datetime

from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetAction(Get):
    action_id: int


@dataclass(kw_only=True)
class GetAllActions(GetAll):
    company_id: int | None = None
    contact_id: int | None = None
    assigned_to: str | None = None  # "me" or a user id
    status: str | None = None
    priority: str | None = None
    action_type: str | None = None
    channel: str | None = None
    outcome: str | None = None
    due: str | None = None  # overdue, today or this_week
    due_from: datetime | None = None
    due_to: datetime | None = None

    @property
    def named_filters(self) -> dict:
        assignee = self.user_id if self.assigned_to == "me" else (int(self.assigned_to) if self.assigned_to else None)
        return {
            "company_id": self.company_id, "contact_id": self.contact_id, "assigned_to_id": assignee, "status": self.status,
            "priority": self.priority, "action_type": self.action_type, "channel": self.channel, "outcome": self.outcome,
        }
