from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictCharField
from tradepilot_apps.companies.dataclasses.request.update.legal_entity import DecideLegalEntity, LookupLegalEntity


class DecideLegalEntitySerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)
    legal_entity_id = serializers.IntegerField(min_value=1)
    note = StrictCharField(max_length=500, required=False, allow_blank=True)

    def create(self, validated_data: dict) -> DecideLegalEntity:
        return DecideLegalEntity(**validated_data)


class LookupLegalEntitySerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> LookupLegalEntity:
        return LookupLegalEntity(**validated_data)
