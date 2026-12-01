from rest_framework import serializers

from tradepilot_apps.research.dataclasses.request.get.company_overview import GetCompanyOverview


class GetCompanyOverviewSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetCompanyOverview:
        return GetCompanyOverview(**validated_data)
