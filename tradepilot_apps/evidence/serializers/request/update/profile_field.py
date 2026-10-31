from rest_framework import serializers

from tradepilot_apps.evidence.dataclasses.request.update.profile_field import ClearProfileField, UpdateProfileField


class UpdateProfileFieldSerializer(serializers.Serializer):
    """Set a sales-owned field. `value` is any JSON value of the field's data type; it is checked against the
    dictionary row (type, enum values). To empty a field use `profile/field/clear/`, not null."""

    company_id = serializers.IntegerField(min_value=1)
    field_key = serializers.CharField(max_length=255)
    value = serializers.JSONField(allow_null=False)

    def create(self, validated_data: dict) -> UpdateProfileField:
        return UpdateProfileField(**validated_data)


class ClearProfileFieldSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)
    field_key = serializers.CharField(max_length=255)

    def create(self, validated_data: dict) -> ClearProfileField:
        return ClearProfileField(**validated_data)
