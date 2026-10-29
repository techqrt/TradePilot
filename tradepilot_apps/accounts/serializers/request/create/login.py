from rest_framework import serializers

from tradepilot_apps.accounts.dataclasses.request.create.login import Login
from tradepilot_apps.accounts.models.user import normalize_email


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)

    def validate_email(self, value: str) -> str:
        return normalize_email(value)

    def create(self, validated_data: dict) -> Login:
        return Login(**validated_data)
