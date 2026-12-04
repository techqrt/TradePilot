from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.accounts.dataclasses.request.update.user import ResetPassword, UpdateUser
from tradepilot_apps.accounts.models import UserRole
from tradepilot_apps.common.serializers.fields import StrictBooleanField, StrictCharField, StrictChoiceField


class UpdateUserSerializer(serializers.Serializer):
    """Send only what changes. The email is the sign-in name and cannot be changed here."""

    target_user_id = serializers.IntegerField(min_value=1)
    name = StrictCharField(max_length=255, required=False)
    role = StrictChoiceField(choices=UserRole.choices, required=False)
    is_active = StrictBooleanField(required=False)

    def validate(self, attrs: dict) -> dict:
        if set(attrs) == {"target_user_id"}:
            raise serializers.ValidationError({"non_field_errors": [Constants.nothing_to_update]})
        return attrs

    def create(self, validated_data: dict) -> UpdateUser:
        fields = dict(validated_data)
        return UpdateUser(target_user_id=fields.pop("target_user_id"), fields=fields)


class ResetPasswordSerializer(serializers.Serializer):
    """Shape only. The strength rules need the user, so the view applies them."""

    target_user_id = serializers.IntegerField(min_value=1)
    new_password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)

    def create(self, validated_data: dict) -> ResetPassword:
        return ResetPassword(**validated_data)
