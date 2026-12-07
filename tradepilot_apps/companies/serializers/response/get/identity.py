from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class IdentityCompanyRefSerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    companyName = serializers.CharField()


class IdentityEntitySerializer(serializers.Serializer):
    legalEntityId = serializers.IntegerField()
    lei = serializers.CharField(allow_null=True)
    legalName = serializers.CharField()
    jurisdiction = serializers.CharField()


class IdentityRelatedEntitySerializer(IdentityEntitySerializer):
    relationshipType = serializers.CharField()


class IdentityNameSerializer(serializers.Serializer):
    aliasId = serializers.IntegerField()
    aliasType = serializers.CharField()
    value = serializers.CharField()
    verificationStatus = serializers.CharField()


class IdentityLinkSerializer(serializers.Serializer):
    relationshipId = serializers.IntegerField()
    relationshipType = serializers.CharField()
    direction = serializers.CharField(help_text="OUTGOING: recorded on this company. INCOMING: recorded on the other one.")
    otherCompanyId = serializers.IntegerField(allow_null=True)
    otherName = serializers.CharField()
    verificationStatus = serializers.CharField()


class IdentityDuplicateSerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    companyName = serializers.CharField()
    primaryDomain = serializers.CharField(allow_null=True)
    countryCode = serializers.CharField(allow_null=True)
    reason = serializers.CharField()


class CompanyIdentitySerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    companyName = serializers.CharField()
    entityKind = serializers.CharField()
    primaryDomain = serializers.CharField(allow_null=True)
    countryCode = serializers.CharField(allow_null=True)
    identityConfidence = serializers.IntegerField(allow_null=True)
    identityResolvedAt = serializers.DateTimeField(allow_null=True)
    mergedInto = IdentityCompanyRefSerializer(allow_null=True)
    legalEntity = IdentityEntitySerializer(allow_null=True)
    candidateCount = serializers.IntegerField()
    parents = IdentityRelatedEntitySerializer(many=True)
    subsidiaries = IdentityRelatedEntitySerializer(many=True)
    names = IdentityNameSerializer(many=True)
    links = IdentityLinkSerializer(many=True)
    mergedFrom = IdentityCompanyRefSerializer(many=True)
    possibleDuplicates = IdentityDuplicateSerializer(many=True)
    possibleDuplicateCount = serializers.IntegerField()


class CompanyIdentityResponseSerializer(EnvelopeSerializer):
    data = CompanyIdentitySerializer()
