from django.utils import timezone
from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.models import Channel, Priority
from tradepilot_apps.common.serializers.fields import AwareDateTimeField, StrictCharField, StrictChoiceField
from tradepilot_apps.notes_actions.dataclasses.request.create.action import CreateAction
from tradepilot_apps.notes_actions.models.action import ActionOutcome, ActionStatus, ActionType, ResponseSentiment

CURRENCY_PATTERN = r"^[A-Za-z]{3}$"
# A new action is a draft, scheduled (OPEN), or already done ("Log activity"). The rest are reached with update_status.
CREATE_STATUSES = [(status.value, status.label) for status in (ActionStatus.DRAFT, ActionStatus.OPEN, ActionStatus.DONE)]


class ActionFieldsSerializer(serializers.Serializer):
    """The columns of an action a person can set. Origin, the source suggestion, the creator and the completion time
    are never taken from a request (completion is stamped when an action is finished)."""

    contact_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    channel = StrictChoiceField(choices=Channel.choices, required=False, allow_null=True)
    subject = serializers.CharField(max_length=500, required=False, allow_null=True, allow_blank=True)
    message = serializers.CharField(max_length=10000, required=False, allow_null=True, allow_blank=True)
    priority = StrictChoiceField(choices=Priority.choices, required=False)
    due_at = AwareDateTimeField(required=False, allow_null=True)
    assigned_to_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    outcome = StrictChoiceField(choices=ActionOutcome.choices, required=False, allow_null=True)
    response_sentiment = StrictChoiceField(choices=ResponseSentiment.choices, required=False, allow_null=True)
    outcome_note = serializers.CharField(max_length=5000, required=False, allow_null=True, allow_blank=True)
    quotation_value = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False, allow_null=True)
    quotation_currency = serializers.RegexField(CURRENCY_PATTERN, required=False, allow_null=True, allow_blank=True)


class CreateActionSerializer(ActionFieldsSerializer):
    company_id = serializers.IntegerField(min_value=1)
    action_type = StrictChoiceField(choices=ActionType.choices)
    title = StrictCharField(max_length=255, required=False)
    status = StrictChoiceField(choices=CREATE_STATUSES, default=ActionStatus.DRAFT)
    completed_at = AwareDateTimeField(required=False)

    def validate(self, attrs: dict) -> dict:
        finished = attrs["status"] == ActionStatus.DONE
        if not finished and not attrs.get("title"):
            raise serializers.ValidationError({"title": [Constants.title_required]})
        if finished and not attrs.get("outcome"):
            raise serializers.ValidationError({"outcome": [Constants.outcome_required_to_log]})
        if "completed_at" in attrs and not finished:
            raise serializers.ValidationError({"completed_at": [Constants.completed_at_only_when_done]})
        if finished and attrs.get("completed_at") and attrs["completed_at"] > timezone.now():
            raise serializers.ValidationError({"completed_at": [Constants.completed_at_future]})
        return attrs

    def create(self, validated_data: dict) -> CreateAction:
        return CreateAction(**validated_data)
