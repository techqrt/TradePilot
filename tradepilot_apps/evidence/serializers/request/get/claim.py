from rest_framework import serializers

from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.evidence.dataclasses.request.get.claim import GetAllClaims, GetClaim


class GetClaimSerializer(GetSerializer):
    claim_id = serializers.IntegerField(min_value=1)
    include_restricted = serializers.BooleanField(required=False, default=False)

    def create(self, validated_data: dict) -> GetClaim:
        return GetClaim(**validated_data)


class GetAllClaimsSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllClaims
    filter_names = ("company_id", "field_key", "verification_status", "conflict_set_id", "source_type")

    company_id = OptionalIntegerField(min_value=1)
    field_key = serializers.CharField(max_length=255, required=False, allow_blank=True, default=None)
    verification_status = StrictChoiceField(choices=VerificationStatus.choices, required=False, allow_blank=True, default=None)
    conflict_set_id = OptionalIntegerField(min_value=1)
    source_type = StrictChoiceField(choices=SourceType.choices, required=False, allow_blank=True, default=None)
    current_only = serializers.BooleanField(required=False, default=False)
    include_restricted = serializers.BooleanField(required=False, default=False)
