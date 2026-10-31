from rest_framework import serializers

from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.notes_actions.dataclasses.request.get.suggestion import GetAllSuggestions, GetSuggestion
from tradepilot_apps.notes_actions.models.action_suggestion import SuggestionState, SuggestionType


class GetSuggestionSerializer(GetSerializer):
    suggestion_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetSuggestion:
        return GetSuggestion(**validated_data)


class GetAllSuggestionsSerializer(FilteredGetAllSerializer):
    """All filters are optional and a blank one means not sent. Low-confidence suggestions are never hidden unless
    you ask for `min_confidence`."""

    dataclass_type = GetAllSuggestions
    filter_names = ("company_id", "contact_id", "state", "suggestion_type", "verification_status", "min_confidence")

    company_id = OptionalIntegerField(min_value=1)
    contact_id = OptionalIntegerField(min_value=1)
    state = StrictChoiceField(choices=SuggestionState.choices, required=False, allow_blank=True, default=None)
    suggestion_type = StrictChoiceField(choices=SuggestionType.choices, required=False, allow_blank=True, default=None)
    verification_status = StrictChoiceField(choices=VerificationStatus.choices, required=False, allow_blank=True, default=None)
    min_confidence = OptionalIntegerField(min_value=0, max_value=100)
