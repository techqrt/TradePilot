from rest_framework import serializers

from tradepilot_apps.companies.dataclasses.request.update.contact_verify import VerifyContact


class VerifyContactSerializer(serializers.Serializer):
    contact_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> VerifyContact:
        return VerifyContact(**validated_data)
