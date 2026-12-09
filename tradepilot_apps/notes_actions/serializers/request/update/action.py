from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.serializers.fields import AwareDateTimeField, StrictCharField, StrictChoiceField
from tradepilot_apps.notes_actions.dataclasses.request.update.action import UpdateAction
from tradepilot_apps.notes_actions.models.action import ActionType
from tradepilot_apps.notes_actions.serializers.request.create.action import ActionFieldsSerializer


class UpdateActionSerializer(ActionFieldsSerializer):
    """Send only what changes. A field set to null is cleared (where it may be empty); the title, type and priority
    cannot be cleared. The status changes only through `update_status`; the company cannot change."""

    action_id = serializers.IntegerField(min_value=1)
    expected_updated_at = AwareDateTimeField(required=False)
    action_type = StrictChoiceField(choices=ActionType.choices, required=False)
    title = StrictCharField(max_length=255, required=False)

    def validate(self, attrs: dict) -> dict:
        if set(attrs) - {"expected_updated_at"} == {"action_id"}:
            raise serializers.ValidationError({"non_field_errors": [Constants.nothing_to_update]})
        return attrs

    def create(self, validated_data: dict) -> UpdateAction:
        fields = dict(validated_data)
        return UpdateAction(action_id=fields.pop("action_id"), expected_updated_at=fields.pop("expected_updated_at", None), fields=fields)
