from rest_framework import serializers

from tradepilot_apps.accounts.dataclasses.request.update.password import ChangePassword


class ChangePasswordSerializer(serializers.Serializer):
    """Shape only. The strength rules need the user, so the view applies them."""

    current_password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)

    def create(self, validated_data: dict) -> ChangePassword:
        return ChangePassword(**validated_data)
