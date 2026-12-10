from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.companies.serializers.response.get.pipeline import StageSummarySerializer, StageTotalsSerializer


class ProspectsSerializer(serializers.Serializer):
    total = serializers.IntegerField(help_text="Active companies")
    atStartOfMonth = serializers.IntegerField(help_text="Active companies created before the first of this month (server time zone)")
    changePercent = serializers.FloatField(allow_null=True, help_text="Change since the start of the month; null when there were none")


class SourceCountSerializer(serializers.Serializer):
    value = serializers.CharField(help_text="An allowed value of the internal.lead_source dictionary field")
    count = serializers.IntegerField()


class ProspectsBySourceSerializer(serializers.Serializer):
    days = serializers.IntegerField(help_text="Always 30")
    since = serializers.DateTimeField(help_text="Companies created at or after this moment are counted")
    total = serializers.IntegerField(help_text="Active companies created in the last 30 days")
    bySource = SourceCountSerializer(many=True, help_text="Every allowed lead source in dictionary order, 0 included")
    notSet = serializers.IntegerField(help_text="Of `total`, those without a lead source")


class HighIntentSerializer(serializers.Serializer):
    threshold = serializers.FloatField(allow_null=True, help_text="The HIGH threshold of the active scoring configuration; null when there is none")
    count = serializers.IntegerField(allow_null=True, help_text="Companies whose current score is at or above the threshold; null without a threshold")
    shareOfProspects = serializers.FloatField(allow_null=True)


class DashboardPipelineSerializer(serializers.Serializer):
    open = StageTotalsSerializer(help_text="Every stage except Won and Lost")
    stages = StageSummarySerializer(many=True)
    noStage = StageTotalsSerializer()
    unrecognised = StageTotalsSerializer()


class DashboardCompanySerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    displayName = serializers.CharField()
    countryCode = serializers.CharField(allow_null=True)
    ownerName = serializers.CharField(allow_null=True)
    stage = serializers.CharField(allow_null=True)
    score = serializers.IntegerField(allow_null=True, help_text="The current score: the latest manual one, else the latest system one")
    scoreType = serializers.CharField(allow_null=True)
    priorityTier = serializers.CharField(allow_null=True)


class RecentProspectSerializer(DashboardCompanySerializer):
    createdAt = serializers.DateTimeField()


class DashboardFollowUpsSerializer(serializers.Serializer):
    open = serializers.IntegerField(help_text="Open and in-progress follow-ups")
    overdue = serializers.IntegerField()


class DashboardSerializer(serializers.Serializer):
    currency = serializers.CharField()
    prospects = ProspectsSerializer()
    prospectsBySource = ProspectsBySourceSerializer()
    highIntent = HighIntentSerializer()
    pipeline = DashboardPipelineSerializer()
    priorityAccounts = DashboardCompanySerializer(many=True)
    recentProspects = RecentProspectSerializer(many=True)
    contacts = serializers.IntegerField()
    followUps = DashboardFollowUpsSerializer()
    waitingSuggestions = serializers.IntegerField()


class DashboardResponseSerializer(EnvelopeSerializer):
    data = DashboardSerializer()
