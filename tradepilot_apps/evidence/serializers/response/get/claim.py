from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ClaimSerializer(serializers.Serializer):
    """One claim of the evidence object. Every field is optional because callers may select columns with `values`."""

    claimId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    fieldDefinitionId = serializers.IntegerField(required=False)
    fieldKey = serializers.CharField(required=False)
    fieldLabel = serializers.CharField(required=False)
    value = serializers.JSONField(required=False, allow_null=True)
    sourceType = serializers.CharField(required=False)
    sourceId = serializers.IntegerField(required=False, allow_null=True)
    sourceTitle = serializers.CharField(required=False, allow_null=True)
    sourceUrl = serializers.CharField(required=False, allow_null=True)
    sourcePublisher = serializers.CharField(required=False, allow_null=True)
    sourceProvider = serializers.CharField(required=False, allow_null=True)
    sourceDate = serializers.DateField(required=False, allow_null=True)
    retrievedAt = serializers.DateTimeField(required=False, allow_null=True)
    complianceStatus = serializers.CharField(required=False, allow_null=True)
    supportingEvidence = serializers.CharField(required=False, allow_blank=True)
    evidenceScope = serializers.CharField(required=False, allow_null=True)
    confidence = serializers.IntegerField(required=False, allow_null=True)
    lastVerifiedAt = serializers.DateTimeField(required=False, allow_null=True)
    verificationStatus = serializers.CharField(required=False)
    conflictSetId = serializers.IntegerField(required=False, allow_null=True)
    supersededById = serializers.IntegerField(required=False, allow_null=True)
    isAiGenerated = serializers.BooleanField(required=False)
    extractedBy = serializers.CharField(required=False, allow_blank=True)
    enteredById = serializers.IntegerField(required=False, allow_null=True)
    researchRunId = serializers.IntegerField(required=False, allow_null=True)
    intakeId = serializers.IntegerField(required=False, allow_null=True)
    createdAt = serializers.DateTimeField(required=False)


class ClaimResponseSerializer(EnvelopeSerializer):
    data = ClaimSerializer()
