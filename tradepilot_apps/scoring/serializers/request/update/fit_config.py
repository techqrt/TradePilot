from rest_framework import serializers

from tradepilot_apps.scoring.dataclasses.request.update.fit_config import ActivateFitConfig


class ActivateFitConfigSerializer(serializers.Serializer):
    fit_config_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> ActivateFitConfig:
        return ActivateFitConfig(**validated_data)
