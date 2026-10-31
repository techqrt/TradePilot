from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.notes_actions.serializers.response.get.action import ActionSerializer


class SuggestionSerializer(serializers.Serializer):
    """A recommendation, labelled as one. Every field is optional because callers may select columns with `values`.
    `evidenceClaimIds` is returned by get, accept and dismiss (lists have `evidenceClaimCount`)."""

    label = serializers.CharField(required=False)
    suggestionId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    companyName = serializers.CharField(required=False)
    contactId = serializers.IntegerField(required=False, allow_null=True)
    contactName = serializers.CharField(required=False, allow_null=True)
    suggestionType = serializers.CharField(required=False)
    title = serializers.CharField(required=False)
    body = serializers.CharField(required=False, allow_blank=True)
    rationale = serializers.CharField(required=False)
    missingInformation = serializers.CharField(required=False, allow_blank=True)
    suggestedWindow = serializers.CharField(required=False, allow_null=True)
    priorityHint = serializers.CharField(required=False, allow_null=True)
    verificationStatus = serializers.CharField(required=False)
    confidence = serializers.IntegerField(required=False, allow_null=True)
    generatedBy = serializers.CharField(required=False)
    researchRunId = serializers.IntegerField(required=False, allow_null=True)
    generatedAt = serializers.DateTimeField(required=False)
    state = serializers.CharField(required=False)
    decidedById = serializers.IntegerField(required=False, allow_null=True)
    decidedByName = serializers.CharField(required=False, allow_null=True)
    decidedAt = serializers.DateTimeField(required=False, allow_null=True)
    decisionReason = serializers.CharField(required=False, allow_null=True)
    overrideReason = serializers.CharField(required=False, allow_null=True)
    acceptedActionId = serializers.IntegerField(required=False, allow_null=True)
    evidenceClaimCount = serializers.IntegerField(required=False)
    evidenceSourceCategoryCount = serializers.IntegerField(required=False)
    evidenceClaimIds = serializers.ListField(child=serializers.IntegerField(), required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class SuggestionResponseSerializer(EnvelopeSerializer):
    data = SuggestionSerializer()


class AcceptedSuggestionSerializer(serializers.Serializer):
    suggestion = SuggestionSerializer()
    action = ActionSerializer()


class AcceptSuggestionResponseSerializer(EnvelopeSerializer):
    data = AcceptedSuggestionSerializer()
