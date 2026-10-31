from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.serializers.fields import OptionalIntegerField
from tradepilot_apps.evidence.dataclasses.request.update.conflict import ResolveConflict


class ResolveConflictSerializer(serializers.Serializer):
    """Choose one of the conflict's own claims, or accept the disagreement as unresolved. A note is always required."""

    conflict_id = serializers.IntegerField(min_value=1)
    claim_id = OptionalIntegerField(min_value=1)
    accept_as_unresolved = serializers.BooleanField(required=False, default=False)
    note = serializers.CharField(max_length=5000)

    def validate(self, attrs: dict) -> dict:
        if (attrs.get("claim_id") is None) == (not attrs["accept_as_unresolved"]):
            raise serializers.ValidationError({"non_field_errors": [Constants.claim_or_unresolved]})
        return attrs

    def create(self, validated_data: dict) -> ResolveConflict:
        return ResolveConflict(**validated_data)
