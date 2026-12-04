from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.serializers.fields import StrictCharField
from tradepilot_apps.tanshu.dataclasses.request.update.capability import UpdateCapability, UpdateProfile
from tradepilot_apps.tanshu.serializers.request.create.capability import CapabilityFieldsSerializer
from tradepilot_apps.tanshu.serializers.request.fields import long_text, text_list


class UpdateCapabilitySerializer(CapabilityFieldsSerializer):
    """Send only what changes. A number or currency set to null is cleared; the category and product name cannot be."""

    capability_id = serializers.IntegerField(min_value=1)
    category = StrictCharField(max_length=255, required=False)
    product_name = StrictCharField(max_length=255, required=False)

    def validate(self, attrs: dict) -> dict:
        if set(attrs) == {"capability_id"}:
            raise serializers.ValidationError({"non_field_errors": [Constants.nothing_to_update]})
        return attrs

    def create(self, validated_data: dict) -> UpdateCapability:
        fields = dict(validated_data)
        return UpdateCapability(capability_id=fields.pop("capability_id"), fields=fields)


class UpdateProfileSerializer(serializers.Serializer):
    """Send only what changes; the first save creates the record."""

    company_name = StrictCharField(max_length=255, required=False, allow_null=True, allow_blank=True)
    website = serializers.URLField(max_length=500, required=False, allow_null=True, allow_blank=True)
    overview = long_text()
    sales_strengths = long_text()
    sourcing_strengths = long_text()
    target_customer_types = text_list()
    target_markets = text_list()

    def validate(self, attrs: dict) -> dict:
        if not attrs:
            raise serializers.ValidationError({"non_field_errors": [Constants.nothing_to_update]})
        return attrs

    def create(self, validated_data: dict) -> UpdateProfile:
        return UpdateProfile(fields=dict(validated_data))
