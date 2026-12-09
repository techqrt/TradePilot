from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import AwareDateTimeField, StrictChoiceField
from tradepilot_apps.notes_actions.dataclasses.request.update.action_status import UpdateActionStatus
from tradepilot_apps.notes_actions.models.action import ActionOutcome, ActionStatus, ResponseSentiment

# DRAFT is a starting point, never a destination.
TARGET_STATUSES = [(status.value, status.label) for status in
                   (ActionStatus.OPEN, ActionStatus.IN_PROGRESS, ActionStatus.DONE, ActionStatus.CANCELLED)]


class UpdateActionStatusSerializer(serializers.Serializer):
    """Move an action along the allowed table. Scheduling (OPEN) needs an assignee and a due time (sent here or already
    set); DONE needs an outcome; reopening a DONE or CANCELLED action needs a reason in `outcome_note`."""

    action_id = serializers.IntegerField(min_value=1)
    expected_updated_at = AwareDateTimeField(required=False)
    status = StrictChoiceField(choices=TARGET_STATUSES)
    outcome = StrictChoiceField(choices=ActionOutcome.choices, required=False)
    outcome_note = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    response_sentiment = StrictChoiceField(choices=ResponseSentiment.choices, required=False)
    assigned_to_id = serializers.IntegerField(min_value=1, required=False)
    due_at = AwareDateTimeField(required=False)

    def create(self, validated_data: dict) -> UpdateActionStatus:
        return UpdateActionStatus(**validated_data)
