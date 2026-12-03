from rest_framework import serializers

from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.companies.dataclasses.request.get.legal_entity import GetCompanyLegalEntities, GetRegistryData


class GetCompanyLegalEntitiesSerializer(GetSerializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetCompanyLegalEntities:
        return GetCompanyLegalEntities(**validated_data)


class GetRegistryDataSerializer(GetSerializer):
    company_id = serializers.IntegerField(min_value=1)
    legal_entity_id = serializers.IntegerField(min_value=1)
    dataset = serializers.RegexField(r"^[A-Za-z0-9._-]{1,80}$")
    page = serializers.IntegerField(min_value=1, required=False, default=1)

    def create(self, validated_data: dict) -> GetRegistryData:
        return GetRegistryData(**validated_data)
