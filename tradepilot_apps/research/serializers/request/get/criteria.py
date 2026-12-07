from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.research.dataclasses.request.get.criteria import GetAllCriteria, GetCriteria, GetCriteriaOptions
from tradepilot_apps.research.models import Recency, ResearchDepth


class GetCriteriaSerializer(GetSerializer):
    criteria_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetCriteria:
        return GetCriteria(**validated_data)


class GetCriteriaOptionsSerializer(GetSerializer):
    def create(self, validated_data: dict) -> GetCriteriaOptions:
        return GetCriteriaOptions(**validated_data)


class GetAllCriteriaSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllCriteria
    filter_names = ("depth", "recency", "created_by_id")

    depth = StrictChoiceField(choices=ResearchDepth.choices, required=False, allow_blank=True, default=None)
    recency = StrictChoiceField(choices=Recency.choices, required=False, allow_blank=True, default=None)
    created_by_id = OptionalIntegerField(min_value=1, required=False, allow_null=True, default=None)
