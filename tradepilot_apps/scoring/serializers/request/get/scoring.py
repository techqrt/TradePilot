from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.scoring.dataclasses.request.get.scoring import GetAllConfigs, GetAllScores, GetConfig, GetScore
from tradepilot_apps.scoring.models import ConfigStatus, PriorityTier, ScoredByType


class GetConfigSerializer(serializers.Serializer):
    config_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetConfig:
        return GetConfig(**validated_data)


class GetAllConfigsSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllConfigs
    filter_names = ("status",)

    status = StrictChoiceField(choices=ConfigStatus.choices, required=False, allow_blank=True, default=None)


class GetScoreSerializer(serializers.Serializer):
    score_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetScore:
        return GetScore(**validated_data)


class GetAllScoresSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllScores
    filter_names = ("company_id", "config_id", "priority_tier", "scored_by_type")

    company_id = OptionalIntegerField(min_value=1)
    config_id = OptionalIntegerField(min_value=1)
    priority_tier = StrictChoiceField(choices=PriorityTier.choices, required=False, allow_blank=True, default=None)
    scored_by_type = StrictChoiceField(choices=ScoredByType.choices, required=False, allow_blank=True, default=None)
