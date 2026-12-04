from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class QueueSummarySerializer(serializers.Serializer):
    records = serializers.IntegerField()
    scored = serializers.IntegerField()
    pending = serializers.IntegerField()
    averageScore = serializers.FloatField(allow_null=True, help_text="Of the current scores, one decimal; null when nothing is scored")


class QueueSummaryResponseSerializer(EnvelopeSerializer):
    data = QueueSummarySerializer()
