from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class CompanySerializer(serializers.Serializer):
    """The company as the API returns it. Every field is optional because callers may select columns with `values`."""

    companyId = serializers.IntegerField(required=False)
    displayName = serializers.CharField(required=False)
    entityKind = serializers.CharField(required=False)
    primaryDomain = serializers.CharField(required=False, allow_null=True)
    countryCode = serializers.CharField(required=False, allow_null=True)
    identityConfidence = serializers.IntegerField(required=False, allow_null=True)
    identityResolvedAt = serializers.DateTimeField(required=False, allow_null=True)
    ownerId = serializers.IntegerField(required=False, allow_null=True)
    ownerName = serializers.CharField(required=False, allow_null=True)
    externalRef = serializers.CharField(required=False, allow_null=True)
    mergedIntoId = serializers.IntegerField(required=False, allow_null=True)
    createdById = serializers.IntegerField(required=False)
    createdByName = serializers.CharField(required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class CompanyResponseSerializer(EnvelopeSerializer):
    data = CompanySerializer()
