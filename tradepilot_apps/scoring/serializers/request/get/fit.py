from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.scoring.dataclasses.request.get.fit import GetAllFitScores, GetFitConfig


class GetFitConfigSerializer(serializers.Serializer):
    fit_config_id = OptionalIntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetFitConfig:
        return GetFitConfig(**validated_data)


class GetAllFitScoresSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllFitScores
    filter_names = ("company_id", "fit_config_id")

    company_id = OptionalIntegerField(min_value=1)
    fit_config_id = OptionalIntegerField(min_value=1)
