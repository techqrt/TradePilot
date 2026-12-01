from rest_framework import serializers

from tradepilot_apps.scoring.dataclasses.request.update.config import ActivateConfig


class ActivateConfigSerializer(serializers.Serializer):
    config_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> ActivateConfig:
        return ActivateConfig(**validated_data)
