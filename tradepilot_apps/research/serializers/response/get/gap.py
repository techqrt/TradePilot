from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class GapSerializer(serializers.Serializer):
    """One research gap: what is still unknown and why. Every field is optional because callers may select columns with `values`."""

    gapId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    fieldDefinitionId = serializers.IntegerField(required=False, allow_null=True)
    fieldKey = serializers.CharField(required=False, allow_null=True)
    fieldLabel = serializers.CharField(required=False, allow_null=True)
    description = serializers.CharField(required=False)
    reason = serializers.CharField(required=False)
    recommendedResearch = serializers.CharField(required=False, allow_blank=True)
    status = serializers.CharField(required=False)
    runId = serializers.IntegerField(required=False, allow_null=True)
    resolvedByClaimId = serializers.IntegerField(required=False, allow_null=True)
    decidedById = serializers.IntegerField(required=False, allow_null=True)
    decidedByName = serializers.CharField(required=False, allow_null=True)
    decidedAt = serializers.DateTimeField(required=False, allow_null=True)
    decisionNote = serializers.CharField(required=False, allow_blank=True)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class GapResponseSerializer(EnvelopeSerializer):
    data = GapSerializer()
