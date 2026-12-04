from rest_framework import serializers

from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.tanshu.dataclasses.request.get.capability import GetAllCapabilities, GetCapability, GetProfile


class GetCapabilitySerializer(GetSerializer):
    capability_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetCapability:
        return GetCapability(**validated_data)


class GetAllCapabilitiesSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllCapabilities
    filter_names = ("category",)

    category = serializers.CharField(max_length=255, required=False, allow_blank=True, default=None)


class GetProfileSerializer(GetSerializer):
    def create(self, validated_data: dict) -> GetProfile:
        return GetProfile(**validated_data)
