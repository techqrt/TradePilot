from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import GetAllSerializer
from tradepilot_apps.companies.dataclasses.request.get.pipeline import GetAllPipeline, GetPipelineSummary
from tradepilot_apps.companies.serializers.request.fields import COUNTRY_CODE_PATTERN
from tradepilot_apps.companies.services.pipeline import STAGE_FILTERS


class GetAllPipelineSerializer(GetAllSerializer):
    dataclass_type = GetAllPipeline

    stage = StrictChoiceField(choices=STAGE_FILTERS, required=False, allow_blank=True, default=None)
    country_code = serializers.RegexField(COUNTRY_CODE_PATTERN, required=False, allow_blank=True, default=None)
    owner_id = OptionalIntegerField(min_value=1)

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        attrs["stage"] = attrs.get("stage") or None
        attrs["country_code"] = (attrs.get("country_code") or "").upper() or None
        return attrs


class GetPipelineSummarySerializer(GetSerializer):
    search_key = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    country_code = serializers.RegexField(COUNTRY_CODE_PATTERN, required=False, allow_blank=True, default=None)
    owner_id = OptionalIntegerField(min_value=1)

    def validate(self, attrs: dict) -> dict:
        attrs["country_code"] = (attrs.get("country_code") or "").upper() or None
        return attrs

    def create(self, validated_data: dict) -> GetPipelineSummary:
        return GetPipelineSummary(**validated_data)
