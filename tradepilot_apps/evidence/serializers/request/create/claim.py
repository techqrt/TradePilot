from rest_framework import serializers

from tradepilot_apps.evidence.dataclasses.request.create.claim import CreateClaim


class CreateClaimSerializer(serializers.Serializer):
    """Evidence typed by a person. The status, source type and confidence are not accepted: the claim is USER_PROVIDED."""

    company_id = serializers.IntegerField(min_value=1)
    field_key = serializers.CharField(max_length=255)
    value = serializers.JSONField(allow_null=False)
    note = serializers.CharField(max_length=5000, required=False, allow_blank=True, default="")

    def create(self, validated_data: dict) -> CreateClaim:
        return CreateClaim(**validated_data)
