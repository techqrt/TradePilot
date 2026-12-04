from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer


class QueueRowSerializer(serializers.Serializer):
    """One company in the scoring queue. Every field is optional because callers may select columns with `values`."""

    companyId = serializers.IntegerField(required=False)
    displayName = serializers.CharField(required=False)
    primaryDomain = serializers.CharField(required=False, allow_null=True)
    countryCode = serializers.CharField(required=False, allow_null=True)
    ownerId = serializers.IntegerField(required=False, allow_null=True)
    ownerName = serializers.CharField(required=False, allow_null=True)
    productCategory = serializers.CharField(required=False, allow_null=True)
    productCategoryStatus = serializers.CharField(required=False, allow_null=True)
    state = serializers.CharField(required=False, help_text="SCORED when the current score has an overall number, else PENDING")
    currentScoreId = serializers.IntegerField(required=False, allow_null=True)
    currentScore = serializers.IntegerField(required=False, allow_null=True, help_text="The latest manual score, else the latest system one")
    currentScoreType = serializers.CharField(required=False, allow_null=True)
    priorityTier = serializers.CharField(required=False, allow_null=True)
    scoredAt = serializers.DateTimeField(required=False, allow_null=True)
    scoreConfigVersion = serializers.IntegerField(required=False, allow_null=True)
    scoredByName = serializers.CharField(required=False, allow_null=True)
    systemScoreId = serializers.IntegerField(required=False, allow_null=True)
    systemScore = serializers.IntegerField(required=False, allow_null=True)
    systemScoredAt = serializers.DateTimeField(required=False, allow_null=True)
    recommendedProduct = serializers.CharField(required=False, allow_null=True)
    recommendedNextAction = serializers.CharField(required=False, allow_null=True)
    pitchAngle = serializers.CharField(required=False, allow_null=True)


class QueuePageSerializer(PageSerializer):
    data = QueueRowSerializer(many=True)


class QueueListResponseSerializer(EnvelopeSerializer):
    data = QueuePageSerializer()
