from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer


class PipelineRowSerializer(serializers.Serializer):
    """One company in the pipeline. Every field is optional because callers may select columns with `values`; unknown is null."""

    companyId = serializers.IntegerField(required=False)
    displayName = serializers.CharField(required=False)
    primaryDomain = serializers.CharField(required=False, allow_null=True)
    countryCode = serializers.CharField(required=False, allow_null=True)
    ownerId = serializers.IntegerField(required=False, allow_null=True)
    ownerName = serializers.CharField(required=False, allow_null=True)
    contactCount = serializers.IntegerField(required=False)
    stage = serializers.CharField(required=False, allow_null=True)
    stageRecognised = serializers.BooleanField(required=False, allow_null=True)
    opportunityValue = serializers.FloatField(required=False, allow_null=True)
    probability = serializers.FloatField(required=False, allow_null=True)
    weightedValue = serializers.FloatField(required=False, allow_null=True)
    currency = serializers.CharField(required=False)
    expectedOrderDate = serializers.CharField(required=False, allow_null=True)
    poStatus = serializers.CharField(required=False, allow_null=True)
    customerStatus = serializers.CharField(required=False, allow_null=True)
    primaryProductCategory = serializers.CharField(required=False, allow_null=True)
    primaryProductCategoryStatus = serializers.CharField(required=False, allow_null=True)
    businessModel = serializers.CharField(required=False, allow_null=True)
    businessModelStatus = serializers.CharField(required=False, allow_null=True)
    latestScore = serializers.IntegerField(required=False, allow_null=True, help_text="The current score: the latest manual one, else the latest system one")
    latestScoreType = serializers.CharField(required=False, allow_null=True)
    systemScore = serializers.IntegerField(required=False, allow_null=True, help_text="The latest system score, whatever is current")
    priorityTier = serializers.CharField(required=False, allow_null=True)
    scoredAt = serializers.DateTimeField(required=False, allow_null=True)
    scoreConfigVersion = serializers.IntegerField(required=False, allow_null=True)


class PipelinePageSerializer(PageSerializer):
    data = PipelineRowSerializer(many=True)


class PipelineListResponseSerializer(EnvelopeSerializer):
    data = PipelinePageSerializer()
