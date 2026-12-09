from rest_framework import serializers

from tradepilot_apps.evidence.dataclasses.request.update.claim_verify import VerifyClaim


class VerifyClaimSerializer(serializers.Serializer):
    claim_id = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=5000)

    def create(self, validated_data: dict) -> VerifyClaim:
        return VerifyClaim(**validated_data)
