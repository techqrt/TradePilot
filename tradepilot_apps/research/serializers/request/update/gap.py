from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictChoiceField
from tradepilot_apps.research.dataclasses.request.update.gap import CloseGap
from tradepilot_apps.research.models import GapStatus


class CloseGapSerializer(serializers.Serializer):
    gap_id = serializers.IntegerField(min_value=1)
    status = StrictChoiceField(choices=GapStatus.choices)
    note = serializers.CharField(max_length=5000)

    def create(self, validated_data: dict) -> CloseGap:
        return CloseGap(**validated_data)
