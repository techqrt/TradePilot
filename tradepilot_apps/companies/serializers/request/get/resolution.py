from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get_all import GetAllSerializer
from tradepilot_apps.companies.dataclasses.request.get.resolution import GetAllCompanyLinks, GetAllResolution
from tradepilot_apps.companies.serializers.request.fields import COUNTRY_CODE_PATTERN
from tradepilot_apps.companies.services.resolution import STATES


class GetAllResolutionSerializer(GetAllSerializer):
    dataclass_type = GetAllResolution

    state = StrictChoiceField(choices=STATES, required=False, allow_blank=True, default=None)
    country_code = serializers.RegexField(COUNTRY_CODE_PATTERN, required=False, allow_blank=True, default=None)
    owner_id = OptionalIntegerField(min_value=1)

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        attrs["state"] = attrs.get("state") or None
        attrs["country_code"] = (attrs.get("country_code") or "").upper() or None
        return attrs


class GetAllCompanyLinksSerializer(GetAllSerializer):
    dataclass_type = GetAllCompanyLinks

    company_id = serializers.IntegerField(min_value=1)
