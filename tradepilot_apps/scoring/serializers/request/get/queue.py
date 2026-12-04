from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import GetAllSerializer
from tradepilot_apps.companies.serializers.request.fields import COUNTRY_CODE_PATTERN
from tradepilot_apps.scoring.dataclasses.request.get.queue import GetAllQueue, GetQueueSummary
from tradepilot_apps.scoring.services.queue import STATES


class GetAllQueueSerializer(GetAllSerializer):
    dataclass_type = GetAllQueue

    state = StrictChoiceField(choices=STATES, required=False, allow_blank=True, default=None)
    category = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    country_code = serializers.RegexField(COUNTRY_CODE_PATTERN, required=False, allow_blank=True, default=None)
    owner_id = OptionalIntegerField(min_value=1)

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        attrs["state"] = attrs.get("state") or None
        attrs["country_code"] = (attrs.get("country_code") or "").upper() or None
        return attrs


class GetQueueSummarySerializer(GetSerializer):
    search_key = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    category = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    country_code = serializers.RegexField(COUNTRY_CODE_PATTERN, required=False, allow_blank=True, default=None)
    owner_id = OptionalIntegerField(min_value=1)

    def validate(self, attrs: dict) -> dict:
        attrs["country_code"] = (attrs.get("country_code") or "").upper() or None
        return attrs

    def create(self, validated_data: dict) -> GetQueueSummary:
        return GetQueueSummary(**validated_data)
