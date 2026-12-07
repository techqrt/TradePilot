from rest_framework import serializers

from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.companies.dataclasses.request.get.search import GetSearch


class GetSearchSerializer(GetSerializer):
    search_key = serializers.CharField(min_length=2, max_length=100, help_text="What to look for, at least 2 characters")
    limit = serializers.IntegerField(min_value=1, max_value=10, required=False, default=5, help_text="Rows per group (1 to 10)")

    def create(self, validated_data: dict) -> GetSearch:
        return GetSearch(**validated_data)
