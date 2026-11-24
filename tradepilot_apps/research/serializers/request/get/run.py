from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.research.dataclasses.request.get.run import GetAllRuns, GetRun
from tradepilot_apps.research.models import RunLane, RunStatus


class GetRunSerializer(serializers.Serializer):
    run_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetRun:
        return GetRun(**validated_data)


class GetAllRunsSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllRuns
    filter_names = ("company_id", "status", "lane")

    company_id = OptionalIntegerField(min_value=1)
    status = StrictChoiceField(choices=RunStatus.choices, required=False, allow_blank=True, default=None)
    lane = StrictChoiceField(choices=RunLane.choices, required=False, allow_blank=True, default=None)
