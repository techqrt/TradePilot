from rest_framework import serializers

from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.companies.dataclasses.request.get.provider_data import GetProviderData


class GetProviderDataSerializer(GetSerializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetProviderData:
        return GetProviderData(**validated_data)
