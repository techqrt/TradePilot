from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class StageTotalsSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    countWithValue = serializers.IntegerField()
    totalValue = serializers.FloatField(allow_null=True, help_text="Null when no company here has a usable value")
    weightedValue = serializers.FloatField(allow_null=True, help_text="Sum of value x probability, where both are known")


class StageSummarySerializer(StageTotalsSerializer):
    stage = serializers.CharField()


class PipelineSummarySerializer(serializers.Serializer):
    currency = serializers.CharField()
    totalCompanies = serializers.IntegerField()
    stages = StageSummarySerializer(many=True)
    noStage = StageTotalsSerializer()
    unrecognised = StageTotalsSerializer()


class PipelineSummaryResponseSerializer(EnvelopeSerializer):
    data = PipelineSummarySerializer()
