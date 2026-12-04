from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictCharField
from tradepilot_apps.tanshu.dataclasses.request.create.capability import CreateCapability
from tradepilot_apps.tanshu.serializers.request.fields import CURRENCY_PATTERN, long_text, text_list

MAX_NUMBER = 2_000_000_000


class CapabilityFieldsSerializer(serializers.Serializer):
    description = long_text()
    differentiators = long_text()
    materials = text_list()
    target_markets = text_list()
    certifications = text_list()
    moq_min = serializers.IntegerField(min_value=0, max_value=MAX_NUMBER, required=False, allow_null=True)
    moq_max = serializers.IntegerField(min_value=0, max_value=MAX_NUMBER, required=False, allow_null=True)
    price_min = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=0, required=False, allow_null=True)
    price_max = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=0, required=False, allow_null=True)
    price_currency = serializers.RegexField(CURRENCY_PATTERN, required=False, allow_null=True, allow_blank=True)
    lead_time_days = serializers.IntegerField(min_value=0, max_value=36500, required=False, allow_null=True)


class CreateCapabilitySerializer(CapabilityFieldsSerializer):
    category = StrictCharField(max_length=255)
    product_name = StrictCharField(max_length=255)

    def create(self, validated_data: dict) -> CreateCapability:
        fields = dict(validated_data)
        return CreateCapability(category=fields.pop("category"), product_name=fields.pop("product_name"), optional_fields=fields)
