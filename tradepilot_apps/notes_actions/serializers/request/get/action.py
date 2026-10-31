from rest_framework import serializers

from tradepilot_apps.common.models import Channel, Priority
from tradepilot_apps.common.serializers.fields import OptionalDateTimeField, OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.notes_actions.dataclasses.request.get.action import GetAction, GetAllActions
from tradepilot_apps.notes_actions.models.action import Action, ActionOutcome, ActionStatus, ActionType


class GetActionSerializer(GetSerializer):
    action_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetAction:
        return GetAction(**validated_data)


class GetAllActionsSerializer(FilteredGetAllSerializer):
    """All filters are optional and a blank one means not sent. `assigned_to` is a user id or `me`. `due` looks at open and
    in-progress actions; `due_from` / `due_to` (ISO 8601, both ends included) bound the due time of every action."""

    dataclass_type = GetAllActions
    filter_names = ("company_id", "contact_id", "assigned_to", "status", "priority", "action_type", "channel", "outcome", "due")

    company_id = OptionalIntegerField(min_value=1)
    contact_id = OptionalIntegerField(min_value=1)
    assigned_to = serializers.RegexField(r"^(me|[0-9]+)$", required=False, allow_blank=True, default=None)
    status = StrictChoiceField(choices=ActionStatus.choices, required=False, allow_blank=True, default=None)
    priority = StrictChoiceField(choices=Priority.choices, required=False, allow_blank=True, default=None)
    action_type = StrictChoiceField(choices=ActionType.choices, required=False, allow_blank=True, default=None)
    channel = StrictChoiceField(choices=Channel.choices, required=False, allow_blank=True, default=None)
    outcome = StrictChoiceField(choices=ActionOutcome.choices, required=False, allow_blank=True, default=None)
    due = StrictChoiceField(choices=[(name, name) for name in Action.DUE_FILTERS], required=False, allow_blank=True, default=None)
    due_from = OptionalDateTimeField()
    due_to = OptionalDateTimeField()

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        if attrs["due_from"] and attrs["due_to"] and attrs["due_from"] > attrs["due_to"]:
            raise serializers.ValidationError({"due_from": "due_from must not be after due_to"})
        return attrs
