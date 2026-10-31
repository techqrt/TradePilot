from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ProfileGapSerializer(serializers.Serializer):
    gapId = serializers.IntegerField()
    reason = serializers.CharField()
    description = serializers.CharField()


class ProfileFieldSerializer(serializers.Serializer):
    """One field of the profile. `verificationStatus` is null when nothing has been researched for it (unknown),
    which is different from every one of the five statuses."""

    fieldDefinitionId = serializers.IntegerField()
    fieldKey = serializers.CharField()
    label = serializers.CharField()
    uiGroup = serializers.CharField(allow_null=True)
    dataType = serializers.CharField()
    cardinality = serializers.CharField()
    ownerType = serializers.CharField()
    enumValues = serializers.JSONField(allow_null=True)
    allowUserEntry = serializers.BooleanField()
    dictionaryStatus = serializers.CharField()
    value = serializers.JSONField(allow_null=True)
    verificationStatus = serializers.CharField(allow_null=True)
    confidence = serializers.IntegerField(allow_null=True)
    lastVerifiedAt = serializers.DateTimeField(allow_null=True)
    hasConflict = serializers.BooleanField()
    conflictSetId = serializers.IntegerField(allow_null=True)
    claimCount = serializers.IntegerField()
    hasRestrictedEvidence = serializers.BooleanField()
    openGaps = ProfileGapSerializer(many=True)


class ProfileModuleSerializer(serializers.Serializer):
    module = serializers.CharField()
    fields = ProfileFieldSerializer(many=True)


class ProfileSerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    companyName = serializers.CharField()
    companyGaps = ProfileGapSerializer(many=True)
    modules = ProfileModuleSerializer(many=True)


class ProfileResponseSerializer(EnvelopeSerializer):
    data = ProfileSerializer()
