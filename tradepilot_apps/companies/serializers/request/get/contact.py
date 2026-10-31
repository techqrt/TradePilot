from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import GetAllSerializer
from tradepilot_apps.companies.dataclasses.request.get.contact import GetAllContacts, GetContact


class GetContactSerializer(GetSerializer):
    contact_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetContact:
        return GetContact(**validated_data)


class GetAllContactsSerializer(GetAllSerializer):
    dataclass_type = GetAllContacts

    company_id = OptionalIntegerField(min_value=1)
