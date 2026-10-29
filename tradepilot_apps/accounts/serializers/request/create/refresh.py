from rest_framework import serializers

from tradepilot_apps.accounts.dataclasses.request.create.refresh import Refresh


class RefreshSerializer(serializers.Serializer):
    refresh = serializers.CharField(max_length=2000, write_only=True)

    def create(self, validated_data: dict) -> Refresh:
        return Refresh(**validated_data)
