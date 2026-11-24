from rest_framework import serializers

from tradepilot_apps.research.dataclasses.request.update.run import CancelRun


class CancelRunSerializer(serializers.Serializer):
    run_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> CancelRun:
        return CancelRun(**validated_data)
