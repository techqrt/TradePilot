from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class BriefFactSerializer(serializers.Serializer):
    fieldKey = serializers.CharField()
    label = serializers.CharField()
    value = serializers.JSONField(allow_null=True)
    verificationStatus = serializers.CharField(allow_null=True)
    confidence = serializers.IntegerField(allow_null=True)
    claimCount = serializers.IntegerField()


class BriefScoreSerializer(serializers.Serializer):
    scoreId = serializers.IntegerField()
    overallScore = serializers.IntegerField(allow_null=True)
    priorityTier = serializers.CharField(allow_null=True)
    configVersion = serializers.IntegerField()
    computedAt = serializers.DateTimeField()
    scoredByType = serializers.CharField()
    systemScore = serializers.IntegerField(allow_null=True, help_text="The latest system score, whatever is current")


class BriefOpportunitySerializer(serializers.Serializer):
    kind = serializers.CharField()
    rank = serializers.IntegerField(allow_null=True)
    title = serializers.CharField()
    rationale = serializers.CharField()
    gapDescription = serializers.CharField(allow_null=True)
    verificationStatus = serializers.CharField()
    claimCount = serializers.IntegerField()
    label = serializers.CharField()


class BriefSuggestionSerializer(serializers.Serializer):
    suggestionId = serializers.IntegerField()
    suggestionType = serializers.CharField()
    title = serializers.CharField()
    priorityHint = serializers.CharField(allow_null=True)
    confidence = serializers.IntegerField(allow_null=True)
    verificationStatus = serializers.CharField()
    label = serializers.CharField()


class BriefContactSerializer(serializers.Serializer):
    contactId = serializers.IntegerField()
    fullName = serializers.CharField()
    jobTitle = serializers.CharField(allow_null=True)
    buyingRole = serializers.CharField(allow_null=True)


class BriefSerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    companyName = serializers.CharField()
    identityConfidence = serializers.IntegerField(allow_null=True)
    facts = BriefFactSerializer(many=True)
    score = BriefScoreSerializer(allow_null=True)
    opportunities = BriefOpportunitySerializer(many=True)
    suggestions = BriefSuggestionSerializer(many=True)
    keyContacts = BriefContactSerializer(many=True)
    openConflicts = serializers.IntegerField()
    openGaps = serializers.IntegerField()
    note = serializers.CharField()


class BriefResponseSerializer(EnvelopeSerializer):
    data = BriefSerializer()


class CoverageLayerSerializer(serializers.Serializer):
    layer = serializers.CharField()
    sourceTypes = serializers.ListField(child=serializers.CharField())
    status = serializers.ChoiceField(choices=["FOUND", "NOT_FOUND"])
    claimCount = serializers.IntegerField()
    fieldCount = serializers.IntegerField()
    latestEvidenceAt = serializers.DateTimeField(allow_null=True)


class CoverageBelowSerializer(serializers.Serializer):
    fieldKey = serializers.CharField()
    label = serializers.CharField()
    categoriesFound = serializers.IntegerField()
    categoriesNeeded = serializers.IntegerField()


class CoverageGapReasonSerializer(serializers.Serializer):
    reason = serializers.CharField()
    count = serializers.IntegerField()


class CoverageSerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    companyName = serializers.CharField()
    layers = CoverageLayerSerializer(many=True)
    layersFound = serializers.IntegerField()
    layersTotal = serializers.IntegerField()
    fieldsWithEvidence = serializers.IntegerField()
    fieldsBelowMinimumCategories = CoverageBelowSerializer(many=True)
    openGapsByReason = CoverageGapReasonSerializer(many=True)


class CoverageResponseSerializer(EnvelopeSerializer):
    data = CoverageSerializer()
