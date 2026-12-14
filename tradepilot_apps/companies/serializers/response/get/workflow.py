from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class TanshuSetupSerializer(serializers.Serializer):
    capabilities = serializers.IntegerField(help_text="Active Tanshu capabilities")
    profileSaved = serializers.BooleanField(help_text="True once the Tanshu profile record exists; completeness is not judged")


class UserImportSerializer(serializers.Serializer):
    batches = serializers.IntegerField(help_text="Uploaded files")
    processed = serializers.IntegerField(help_text="Batches whose import finished")
    failed = serializers.IntegerField(help_text="Batches that failed")
    rowsImported = serializers.IntegerField(help_text="Rows turned into companies, all batches")
    lastImportAt = serializers.DateTimeField(allow_null=True, help_text="When the newest file was uploaded; null without any")


class EntityResolutionSerializer(serializers.Serializer):
    resolved = serializers.IntegerField(help_text="Active companies with a confirmed legal entity or identity confidence at the threshold")
    needsReview = serializers.IntegerField(help_text="Not resolved, with at least one candidate to decide on")
    noCandidates = serializers.IntegerField(help_text="Not resolved and no candidate found")


class ResearchCriteriaCountSerializer(serializers.Serializer):
    saved = serializers.IntegerField(help_text="Saved research criteria")


class RunsFinishedSerializer(serializers.Serializer):
    days = serializers.IntegerField(help_text="Always 30")
    count = serializers.IntegerField(help_text="Runs that ended (any way, cancelled included) in the last 30 days")


class SourceEnrichmentSerializer(serializers.Serializer):
    activeRuns = serializers.IntegerField(help_text="Runs planned or running now")
    companiesResearched = serializers.IntegerField(help_text="Active companies with at least one run that ended other than by cancel")
    companiesNeverResearched = serializers.IntegerField(help_text="The other active companies")
    runsFinished = RunsFinishedSerializer()


class EvidenceCountSerializer(serializers.Serializer):
    openConflicts = serializers.IntegerField(help_text="Conflicts on active companies still waiting for a decision")
    openGaps = serializers.IntegerField(help_text="Open research gaps on active companies")


class ScoringCountSerializer(serializers.Serializer):
    records = serializers.IntegerField(help_text="Active companies")
    scored = serializers.IntegerField(help_text="With a current score")
    pending = serializers.IntegerField(help_text="Without one")
    averageScore = serializers.FloatField(allow_null=True, help_text="Average current score; null when nothing is scored")


class SalesActionSerializer(serializers.Serializer):
    openFollowUps = serializers.IntegerField(help_text="Open and in-progress follow-ups")
    overdueFollowUps = serializers.IntegerField()
    waitingSuggestions = serializers.IntegerField(help_text="Suggestions nobody has accepted or dismissed yet")
    openPipeline = serializers.IntegerField(help_text="Companies in a stage other than Won and Lost")


class WorkflowDataSerializer(serializers.Serializer):
    tanshuSetup = TanshuSetupSerializer()
    userImport = UserImportSerializer()
    entityResolution = EntityResolutionSerializer()
    researchCriteria = ResearchCriteriaCountSerializer()
    sourceEnrichment = SourceEnrichmentSerializer()
    evidence = EvidenceCountSerializer()
    scoring = ScoringCountSerializer()
    salesAction = SalesActionSerializer()


class WorkflowResponseSerializer(EnvelopeSerializer):
    data = WorkflowDataSerializer()
