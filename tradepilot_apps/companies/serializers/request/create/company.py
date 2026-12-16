from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictCharField, StrictChoiceField
from tradepilot_apps.companies.dataclasses.request.create.company import CreateCompany
from tradepilot_apps.companies.models import EntityKind
from tradepilot_apps.companies.serializers.request.fields import COUNTRY_CODE_PATTERN, checked_domain

from tradepilot_apps.intake.models import InputType

NOTES_TYPES = (InputType.SALES_NOTES, InputType.ENQUIRY, InputType.EMAIL_THREAD, InputType.WHATSAPP_THREAD, InputType.MEETING_NOTES)


class CreateCompanySerializer(serializers.Serializer):
    """Identity confidence, merge target and creator are never accepted here: the system writes them."""

    display_name = StrictCharField(max_length=255)
    entity_kind = StrictChoiceField(choices=EntityKind.choices, required=False, allow_null=True)
    primary_domain = serializers.CharField(max_length=255, required=False, allow_null=True, allow_blank=True)
    country_code = serializers.RegexField(COUNTRY_CODE_PATTERN, required=False, allow_null=True, allow_blank=True)
    owner_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    external_ref = serializers.CharField(max_length=255, required=False, allow_null=True, allow_blank=True)

    brand_name = StrictCharField(max_length=255, required=False, allow_null=True, allow_blank=True)
    contact_name = StrictCharField(max_length=255, required=False, allow_null=True, allow_blank=True)
    contact_email = serializers.EmailField(max_length=254, required=False, allow_null=True, allow_blank=True)
    contact_phone = StrictCharField(max_length=50, required=False, allow_null=True, allow_blank=True)
    notes_type = StrictChoiceField(choices=[(kind.value, kind.label) for kind in NOTES_TYPES], required=False, allow_null=True)
    notes_text = StrictCharField(max_length=5000, required=False, allow_null=True, allow_blank=True)
    research_objective = StrictCharField(max_length=1000, required=False, allow_null=True, allow_blank=True)
    criteria_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)

    def validate_primary_domain(self, value: str | None) -> str | None:
        return checked_domain(value)

    def create(self, validated_data: dict) -> CreateCompany:
        return CreateCompany(**validated_data)
