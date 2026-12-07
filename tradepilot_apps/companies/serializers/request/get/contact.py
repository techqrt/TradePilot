from rest_framework import serializers

from tradepilot_apps.common.models import Channel
from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.companies.dataclasses.request.get.contact import GetAllContacts, GetContact
from tradepilot_apps.companies.models.contact import BuyingRole, DataOrigin, Department, InfluenceLevel, Seniority


class GetContactSerializer(GetSerializer):
    contact_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetContact:
        return GetContact(**validated_data)


class GetAllContactsSerializer(FilteredGetAllSerializer):
    """Every filter is optional, a blank one means not sent, and several can be sent together."""

    dataclass_type = GetAllContacts
    filter_names = ("seniority", "department", "buying_role", "influence_level", "preferred_channel", "data_origin",
                    "do_not_contact", "created_by_id")

    company_id = OptionalIntegerField(min_value=1)
    seniority = StrictChoiceField(choices=Seniority.choices, required=False, allow_blank=True, default=None)
    department = StrictChoiceField(choices=Department.choices, required=False, allow_blank=True, default=None)
    buying_role = StrictChoiceField(choices=BuyingRole.choices, required=False, allow_blank=True, default=None)
    influence_level = StrictChoiceField(choices=InfluenceLevel.choices, required=False, allow_blank=True, default=None)
    preferred_channel = StrictChoiceField(choices=Channel.choices, required=False, allow_blank=True, default=None)
    data_origin = StrictChoiceField(choices=DataOrigin.choices, required=False, allow_blank=True, default=None)
    do_not_contact = serializers.RegexField(r"^(true|false)$", required=False, allow_blank=True, default=None)
    created_by_id = OptionalIntegerField(min_value=1)
