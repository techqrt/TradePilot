from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.research.dataclasses.request.get.gap import GetAllGaps
from tradepilot_apps.research.models import GapReason, GapStatus


class GetAllGapsSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllGaps
    filter_names = ("company_id", "status", "reason", "field_key")

    company_id = OptionalIntegerField(min_value=1)
    status = StrictChoiceField(choices=GapStatus.choices, required=False, allow_blank=True, default=None)
    reason = StrictChoiceField(choices=GapReason.choices, required=False, allow_blank=True, default=None)
    field_key = serializers.CharField(max_length=255, required=False, allow_blank=True, default=None)
