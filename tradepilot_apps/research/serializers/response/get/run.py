from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class RunSerializer(serializers.Serializer):
    """One research run, as listed. Every field is optional because callers may select columns with `values`."""

    runId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    companyName = serializers.CharField(required=False)
    status = serializers.CharField(required=False)
    stopReason = serializers.CharField(required=False, allow_null=True)
    lane = serializers.CharField(required=False)
    identityConfidenceAtStart = serializers.IntegerField(required=False, allow_null=True)
    identityConfidenceAtEnd = serializers.IntegerField(required=False, allow_null=True)
    identityOverrideReason = serializers.CharField(required=False, allow_null=True)
    maxSourceQueries = serializers.IntegerField(required=False)
    queriesUsed = serializers.IntegerField(required=False)
    maxGroundedQueries = serializers.IntegerField(required=False)
    groundedQueriesUsed = serializers.IntegerField(required=False)
    criteriaId = serializers.IntegerField(required=False, allow_null=True, help_text="The saved set the run was asked with, if any")
    criteriaName = serializers.CharField(required=False, allow_null=True)
    criteriaQuestions = serializers.ListField(child=serializers.CharField(), required=False, allow_null=True,
                                              help_text="A copy of what the run used; null for a run without criteria")
    criteriaDepth = serializers.CharField(required=False, allow_null=True)
    criteriaEvidenceThreshold = serializers.CharField(required=False, allow_null=True, help_text="Applied when the run ends: fields on one kind of source get a NEEDS_VERIFICATION gap")
    criteriaRecencyDays = serializers.IntegerField(required=False, allow_null=True)
    criteriaSources = serializers.ListField(child=serializers.CharField(), required=False, allow_null=True)
    requestedById = serializers.IntegerField(required=False)
    requestedByName = serializers.CharField(required=False)
    startedAt = serializers.DateTimeField(required=False, allow_null=True)
    finishedAt = serializers.DateTimeField(required=False, allow_null=True)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class StepSerializer(serializers.Serializer):
    stepId = serializers.IntegerField()
    agentType = serializers.CharField()
    position = serializers.IntegerField()
    status = serializers.CharField()
    attempts = serializers.IntegerField()
    queriesUsed = serializers.IntegerField()
    addedEvidence = serializers.BooleanField()
    failureCode = serializers.CharField(allow_blank=True)
    startedAt = serializers.DateTimeField(allow_null=True)
    finishedAt = serializers.DateTimeField(allow_null=True)


class RunCostSerializer(serializers.Serializer):
    estimatedUsd = serializers.CharField(help_text="Estimate at list price, e.g. $0.047500; the invoice is the truth")
    searches = serializers.IntegerField(help_text="Grounded searches that ran (the paid ones)")
    unpricedCalls = serializers.IntegerField(help_text="Paid calls whose model has no known price (counted as 0)")


class RunDetailSerializer(RunSerializer):
    """One run with its steps in order and what it cost so far."""

    steps = StepSerializer(many=True)
    cost = RunCostSerializer()


class RunResponseSerializer(EnvelopeSerializer):
    data = RunDetailSerializer()
