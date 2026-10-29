from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from tradepilot_apps.accounts.dataclasses.request.create.user import CreateUser
from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.accounts.models.user import normalize_email
from tradepilot_apps.common.serializers.fields import StrictChoiceField


class CreateUserSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    name = serializers.CharField(max_length=255)
    role = StrictChoiceField(choices=UserRole.choices, default=UserRole.SALES)
    password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)

    def validate_email(self, value: str) -> str:
        return normalize_email(value)

    def validate(self, attrs: dict) -> dict:
        candidate = User(email=attrs["email"], name=attrs["name"])
        try:
            validate_password(attrs["password"], candidate)
        except DjangoValidationError as error:
            raise serializers.ValidationError({"password": list(error.messages)}) from error
        return attrs

    def create(self, validated_data: dict) -> CreateUser:
        return CreateUser(**validated_data)
