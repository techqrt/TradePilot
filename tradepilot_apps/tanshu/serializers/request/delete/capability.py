from rest_framework import serializers

from tradepilot_apps.tanshu.dataclasses.request.delete.capability import DeleteCapability


class DeleteCapabilitySerializer(serializers.Serializer):
    capability_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> DeleteCapability:
        return DeleteCapability(**validated_data)
