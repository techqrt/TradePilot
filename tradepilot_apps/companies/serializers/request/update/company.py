from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.serializers.fields import AwareDateTimeField, StrictCharField, StrictChoiceField
from tradepilot_apps.companies.dataclasses.request.update.company import UpdateCompany
from tradepilot_apps.companies.models import EntityKind
from tradepilot_apps.companies.serializers.request.fields import COUNTRY_CODE_PATTERN, checked_domain


class UpdateCompanySerializer(serializers.Serializer):
    """Send only what changes. A field set to null is cleared; a field left out is not touched."""

    company_id = serializers.IntegerField(min_value=1)
    expected_updated_at = AwareDateTimeField(required=False)
    display_name = StrictCharField(max_length=255, required=False)
    entity_kind = StrictChoiceField(choices=EntityKind.choices, required=False)
    primary_domain = serializers.CharField(max_length=255, required=False, allow_null=True, allow_blank=True)
    country_code = serializers.RegexField(COUNTRY_CODE_PATTERN, required=False, allow_null=True, allow_blank=True)
    owner_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    external_ref = serializers.CharField(max_length=255, required=False, allow_null=True, allow_blank=True)

    def validate_primary_domain(self, value: str | None) -> str | None:
        return checked_domain(value)

    def validate(self, attrs: dict) -> dict:
        if set(attrs) - {"expected_updated_at"} == {"company_id"}:
            raise serializers.ValidationError({"non_field_errors": [Constants.nothing_to_update]})
        return attrs

    def create(self, validated_data: dict) -> UpdateCompany:
        fields = dict(validated_data)
        return UpdateCompany(company_id=fields.pop("company_id"), expected_updated_at=fields.pop("expected_updated_at", None), fields=fields)
