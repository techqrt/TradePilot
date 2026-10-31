from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.models import FieldModule
from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.dictionary.dataclasses.request.get.field import GetAllFields, GetField
from tradepilot_apps.dictionary.models import DictionaryStatus, OwnerType


class GetFieldSerializer(GetSerializer):
    """Ask for one field by its row id, or by its key (which returns the live version)."""

    field_definition_id = OptionalIntegerField(min_value=1)
    field_key = serializers.CharField(max_length=255, required=False, allow_blank=True, default=None)

    def validate(self, attrs: dict) -> dict:
        attrs["field_key"] = (attrs.get("field_key") or "").strip() or None
        if (attrs.get("field_definition_id") is None) == (attrs["field_key"] is None):
            raise serializers.ValidationError({"non_field_errors": [Constants.one_field_identifier]})
        return attrs

    def create(self, validated_data: dict) -> GetField:
        return GetField(**validated_data)


class GetAllFieldsSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllFields
    filter_names = ("module", "owner_type", "dictionary_status")

    module = StrictChoiceField(choices=FieldModule.choices, required=False, allow_blank=True, default=None)
    owner_type = StrictChoiceField(choices=OwnerType.choices, required=False, allow_blank=True, default=None)
    dictionary_status = StrictChoiceField(choices=DictionaryStatus.choices, required=False, allow_blank=True, default=None)
