from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class FitConfigSerializer(serializers.Serializer):
    fitConfigId = serializers.IntegerField(required=False)
    version = serializers.IntegerField(required=False)
    status = serializers.CharField(required=False)
    weights = serializers.DictField(required=False, help_text="One weight per criterion (MARKET, CATEGORY, CUSTOMER_TYPE, SIZE, PRICE), adding up to 100")
    wantedBands = serializers.ListField(child=serializers.CharField(), required=False)
    wantedPricePositions = serializers.ListField(child=serializers.CharField(), required=False)
    minimumKnownCriteria = serializers.IntegerField(required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    approvedById = serializers.IntegerField(required=False, allow_null=True)
    approvedByName = serializers.CharField(required=False, allow_null=True)
    approvedAt = serializers.DateTimeField(required=False, allow_null=True)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class FitConfigResponseSerializer(EnvelopeSerializer):
    data = FitConfigSerializer()


class FitScoreSerializer(serializers.Serializer):
    """One fit scoring of one company, as listed. `overallScore` null means not enough data (see `explanation`), never zero."""

    fitScoreId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    companyName = serializers.CharField(required=False)
    fitConfigId = serializers.IntegerField(required=False)
    fitConfigVersion = serializers.IntegerField(required=False)
    overallScore = serializers.IntegerField(required=False, allow_null=True)
    explanation = serializers.CharField(required=False, allow_blank=True)
    scoredById = serializers.IntegerField(required=False)
    scoredByName = serializers.CharField(required=False)
    computedAt = serializers.DateTimeField(required=False)
    createdAt = serializers.DateTimeField(required=False)


class FitComponentSerializer(serializers.Serializer):
    criterion = serializers.CharField()
    value = serializers.IntegerField(allow_null=True, help_text="100 = matches what Tanshu wants, 0 = does not; null = not known (see insufficientDataReason)")
    insufficientDataReason = serializers.CharField(allow_blank=True)
    rationale = serializers.CharField(allow_blank=True)
    weightUsed = serializers.FloatField(allow_null=True, help_text="Share of the fit score after the weights were renormalised, in percent")
    evidenceClaimIds = serializers.ListField(child=serializers.IntegerField(), help_text="Claims behind the value; claims from RESTRICTED sources are never listed")


class FitScoreDetailSerializer(FitScoreSerializer):
    components = FitComponentSerializer(many=True)


class FitScoreResponseSerializer(EnvelopeSerializer):
    data = FitScoreDetailSerializer()
