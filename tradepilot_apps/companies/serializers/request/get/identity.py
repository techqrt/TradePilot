from rest_framework import serializers

from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.companies.dataclasses.request.get.identity import GetCompanyIdentity


class GetCompanyIdentitySerializer(GetSerializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetCompanyIdentity:
        return GetCompanyIdentity(**validated_data)
