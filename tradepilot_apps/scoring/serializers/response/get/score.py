from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ScoreSerializer(serializers.Serializer):
    """One scoring of one company, as listed. Every field is optional because callers may select columns with `values`.
    `overallScore` null means there was not enough data (see `explanation`); it is never a zero."""

    scoreId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    companyName = serializers.CharField(required=False)
    configId = serializers.IntegerField(required=False)
    configVersion = serializers.IntegerField(required=False)
    researchRunId = serializers.IntegerField(required=False, allow_null=True)
    overallScore = serializers.IntegerField(required=False, allow_null=True)
    priorityTier = serializers.CharField(required=False, allow_null=True)
    explanation = serializers.CharField(required=False, allow_blank=True)
    scoredByType = serializers.CharField(required=False)
    scoredByName = serializers.CharField(required=False, allow_null=True, help_text="Who entered a manual score; null for a system score")
    recommendedProduct = serializers.CharField(required=False, allow_null=True)
    recommendedNextAction = serializers.CharField(required=False, allow_null=True)
    pitchAngle = serializers.CharField(required=False, allow_null=True)
    computedAt = serializers.DateTimeField(required=False)
    createdAt = serializers.DateTimeField(required=False)


class ComponentSerializer(serializers.Serializer):
    dimension = serializers.CharField()
    value = serializers.IntegerField(allow_null=True, help_text="0 to 100; null = not enough data (see insufficientDataReason)")
    insufficientDataReason = serializers.CharField(allow_blank=True)
    rationale = serializers.CharField(allow_blank=True)
    weightUsed = serializers.FloatField(allow_null=True, help_text="Share of the overall score after the weights were renormalised, in percent")
    evidenceClaimIds = serializers.ListField(child=serializers.IntegerField(), help_text="Claims behind the value; claims from RESTRICTED sources are never listed")


class ScoreDetailSerializer(ScoreSerializer):
    components = ComponentSerializer(many=True)


class ScoreResponseSerializer(EnvelopeSerializer):
    data = ScoreDetailSerializer()
