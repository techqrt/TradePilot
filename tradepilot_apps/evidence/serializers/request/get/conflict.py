from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.evidence.dataclasses.request.get.conflict import GetAllConflicts
from tradepilot_apps.evidence.models import ConflictStatus


class GetAllConflictsSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllConflicts
    filter_names = ("company_id", "status", "field_key")

    company_id = OptionalIntegerField(min_value=1)
    status = StrictChoiceField(choices=ConflictStatus.choices, required=False, allow_blank=True, default=None)
    field_key = serializers.CharField(max_length=255, required=False, allow_blank=True, default=None)
