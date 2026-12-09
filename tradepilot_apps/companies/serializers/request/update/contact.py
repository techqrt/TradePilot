from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.serializers.fields import AwareDateTimeField, StrictBooleanField, StrictCharField
from tradepilot_apps.companies.dataclasses.request.update.contact import UpdateContact
from tradepilot_apps.companies.serializers.request.create.contact import ContactFieldsSerializer


class UpdateContactSerializer(ContactFieldsSerializer):
    """Send only what changes. A field set to null is cleared; a field left out is not touched.
    A contact cannot be moved to another company."""

    contact_id = serializers.IntegerField(min_value=1)
    expected_updated_at = AwareDateTimeField(required=False)
    full_name = StrictCharField(max_length=255, required=False)
    do_not_contact = StrictBooleanField(required=False)

    def validate(self, attrs: dict) -> dict:
        if set(attrs) - {"expected_updated_at"} == {"contact_id"}:
            raise serializers.ValidationError({"non_field_errors": [Constants.nothing_to_update]})
        return attrs

    def create(self, validated_data: dict) -> UpdateContact:
        fields = dict(validated_data)
        return UpdateContact(contact_id=fields.pop("contact_id"), expected_updated_at=fields.pop("expected_updated_at", None), fields=fields)
