from rest_framework import serializers

from tradepilot_apps.common.models import Priority
from tradepilot_apps.common.serializers.fields import AwareDateTimeField, StrictChoiceField
from tradepilot_apps.notes_actions.dataclasses.request.update.suggestion import AcceptSuggestion, DismissSuggestion


class AcceptSuggestionSerializer(serializers.Serializer):
    """"Use suggestion". Everything but the id is an optional override of what the suggestion proposes. The action is a
    DRAFT unless both an assignee and a due time are known."""

    suggestion_id = serializers.IntegerField(min_value=1)
    assigned_to_id = serializers.IntegerField(min_value=1, required=False)
    due_at = AwareDateTimeField(required=False)
    priority = StrictChoiceField(choices=Priority.choices, required=False)
    title = serializers.CharField(max_length=255, required=False)
    message = serializers.CharField(max_length=10000, required=False, allow_blank=True)

    def create(self, validated_data: dict) -> AcceptSuggestion:
        overrides = dict(validated_data)
        return AcceptSuggestion(suggestion_id=overrides.pop("suggestion_id"), overrides=overrides)


class DismissSuggestionSerializer(serializers.Serializer):
    suggestion_id = serializers.IntegerField(min_value=1)
    decision_reason = serializers.CharField(max_length=5000)

    def create(self, validated_data: dict) -> DismissSuggestion:
        return DismissSuggestion(**validated_data)
