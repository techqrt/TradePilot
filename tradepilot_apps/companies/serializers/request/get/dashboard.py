from rest_framework import serializers

from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.companies.dataclasses.request.get.dashboard import GetDashboard


class GetDashboardSerializer(GetSerializer):
    top = serializers.IntegerField(min_value=1, max_value=20, required=False, default=5, help_text="How many priority accounts and recent prospects to list")

    def create(self, validated_data: dict) -> GetDashboard:
        return GetDashboard(**validated_data)
