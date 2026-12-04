from rest_framework import serializers

from tradepilot_apps.common.models import Channel
from tradepilot_apps.common.serializers.fields import StrictBooleanField, StrictCharField, StrictChoiceField
from tradepilot_apps.companies.dataclasses.request.create.contact import CreateContact
from tradepilot_apps.companies.models import BuyingRole, Department, InfluenceLevel, Seniority


class ContactFieldsSerializer(serializers.Serializer):
    """The columns a person can set on a contact. `data_origin`, the verification status and the creator are
    not here: a contact typed in through the API is always user-entered and user-provided."""

    job_title = serializers.CharField(max_length=255, required=False, allow_null=True, allow_blank=True)
    seniority = StrictChoiceField(choices=Seniority.choices, required=False, allow_null=True)
    department = StrictChoiceField(choices=Department.choices, required=False, allow_null=True)
    buying_role = StrictChoiceField(choices=BuyingRole.choices, required=False, allow_null=True)
    influence_level = StrictChoiceField(choices=InfluenceLevel.choices, required=False, allow_null=True)
    email = serializers.EmailField(max_length=254, required=False, allow_null=True, allow_blank=True)
    phone = serializers.CharField(max_length=50, required=False, allow_null=True, allow_blank=True)
    linkedin_url = serializers.URLField(max_length=500, required=False, allow_null=True, allow_blank=True)
    preferred_channel = StrictChoiceField(choices=Channel.choices, required=False, allow_null=True)
    external_ref = serializers.CharField(max_length=255, required=False, allow_null=True, allow_blank=True)


class CreateContactSerializer(ContactFieldsSerializer):
    company_id = serializers.IntegerField(min_value=1)
    full_name = StrictCharField(max_length=255)
    do_not_contact = StrictBooleanField(required=False)

    def create(self, validated_data: dict) -> CreateContact:
        return CreateContact(**validated_data)
