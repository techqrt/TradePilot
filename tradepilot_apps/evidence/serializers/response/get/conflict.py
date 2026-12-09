from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class EarlierDecisionSerializer(serializers.Serializer):
    outcome = serializers.CharField()
    selectedClaimId = serializers.IntegerField(allow_null=True)
    resolutionNote = serializers.CharField()
    resolvedById = serializers.IntegerField()
    resolvedAt = serializers.DateTimeField()
    reopenedById = serializers.IntegerField()
    reopenNote = serializers.CharField()
    reopenedAt = serializers.DateTimeField()


class ConflictSerializer(serializers.Serializer):
    """Competing claims about one field. Every field is optional because callers may select columns with `values`."""

    conflictId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    fieldDefinitionId = serializers.IntegerField(required=False)
    fieldKey = serializers.CharField(required=False)
    fieldLabel = serializers.CharField(required=False)
    status = serializers.CharField(required=False)
    selectedClaimId = serializers.IntegerField(required=False, allow_null=True)
    resolutionNote = serializers.CharField(required=False, allow_blank=True)
    resolvedById = serializers.IntegerField(required=False, allow_null=True)
    resolvedAt = serializers.DateTimeField(required=False, allow_null=True)
    claimCount = serializers.IntegerField(required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)
    earlierDecisions = EarlierDecisionSerializer(many=True, required=False)


class ConflictResponseSerializer(EnvelopeSerializer):
    data = ConflictSerializer()
