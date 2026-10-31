from rest_framework import serializers

from tradepilot_apps.notes_actions.dataclasses.request.get.engagement import GetEngagement


class GetEngagementSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetEngagement:
        return GetEngagement(**validated_data)
