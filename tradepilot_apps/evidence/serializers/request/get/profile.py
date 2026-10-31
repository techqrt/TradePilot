from rest_framework import serializers

from tradepilot_apps.evidence.dataclasses.request.get.profile import GetProfile


class GetProfileSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetProfile:
        return GetProfile(**validated_data)
