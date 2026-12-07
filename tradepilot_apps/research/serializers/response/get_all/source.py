from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.research.services.sources import STATES


class SourceRowSerializer(serializers.Serializer):
    """Null means it does not apply (a source with no adapter has no switch, no limit and no calls). Every field is optional
    because callers may select columns with `values`."""

    sourceKey = serializers.CharField(required=False)
    name = serializers.CharField(required=False)
    description = serializers.CharField(required=False)
    state = serializers.ChoiceField(choices=STATES, required=False)
    providerCode = serializers.CharField(required=False, allow_null=True)
    isEnabled = serializers.BooleanField(required=False, allow_null=True)
    accessVerified = serializers.BooleanField(required=False, allow_null=True)
    accessVerifiedAt = serializers.DateTimeField(required=False, allow_null=True)
    rateLimitPerMinute = serializers.IntegerField(required=False, allow_null=True)
    termsUrl = serializers.CharField(required=False, allow_null=True)
    licenseNotes = serializers.CharField(required=False, allow_blank=True)
    callsLast30Days = serializers.IntegerField(required=False, allow_null=True)
    lastCallAt = serializers.DateTimeField(required=False, allow_null=True)


class SourcePageSerializer(PageSerializer):
    data = SourceRowSerializer(many=True)


class SourceListResponseSerializer(EnvelopeSerializer):
    data = SourcePageSerializer()
