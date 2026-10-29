from rest_framework import serializers

from tradepilot_apps.accounts.dataclasses.request.delete.logout import Logout


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(max_length=2000, write_only=True)

    def create(self, validated_data: dict) -> Logout:
        return Logout(**validated_data)
