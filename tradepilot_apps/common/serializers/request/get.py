from rest_framework import serializers

from tradepilot_apps.common.dataclasses.get import Get

VALUES_PATTERN = r"^[A-Za-z0-9_.,]*$"


class GetSerializer(serializers.Serializer):
    values = serializers.RegexField(
        VALUES_PATTERN, max_length=500, required=False, allow_blank=True, default=""
    )

    def create(self, validated_data: dict) -> Get:
        return Get(**validated_data)
