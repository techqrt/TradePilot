from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import GetAllSerializer
from tradepilot_apps.companies.dataclasses.request.get.company import GetAllCompanies, GetCompany
from tradepilot_apps.companies.models import EntityKind
from tradepilot_apps.companies.serializers.request.fields import COUNTRY_CODE_PATTERN


class GetCompanySerializer(GetSerializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetCompany:
        return GetCompany(**validated_data)


class GetAllCompaniesSerializer(GetAllSerializer):
    """The common list parameters plus the named filters of the company list. A blank filter means 'not sent'."""

    dataclass_type = GetAllCompanies

    entity_kind = StrictChoiceField(choices=EntityKind.choices, required=False, allow_blank=True, default=None)
    country_code = serializers.RegexField(COUNTRY_CODE_PATTERN, required=False, allow_blank=True, default=None)
    owner_id = OptionalIntegerField(min_value=1)
    created_by_id = OptionalIntegerField(min_value=1)

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        attrs["entity_kind"] = attrs.get("entity_kind") or None
        attrs["country_code"] = (attrs.get("country_code") or "").upper() or None
        return attrs
