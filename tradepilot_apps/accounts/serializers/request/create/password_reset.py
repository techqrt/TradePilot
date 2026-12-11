from rest_framework import serializers

from tradepilot_apps.accounts.dataclasses.request.create.password_reset import ForgotPassword, ResetPasswordWithLink
from tradepilot_apps.accounts.models.user import normalize_email


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)

    def validate_email(self, value: str) -> str:
        return normalize_email(value)

    def create(self, validated_data: dict) -> ForgotPassword:
        return ForgotPassword(**validated_data)


class ResetPasswordWithLinkSerializer(serializers.Serializer):
    """Shape only. The link and the password rules need the user, so the view checks them."""

    uid = serializers.CharField(max_length=64)
    token = serializers.CharField(max_length=128)
    new_password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)

    def create(self, validated_data: dict) -> ResetPasswordWithLink:
        return ResetPasswordWithLink(**validated_data)
