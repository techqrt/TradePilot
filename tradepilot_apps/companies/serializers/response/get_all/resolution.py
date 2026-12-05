from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.companies.services.resolution import STATES


class ResolutionRowSerializer(serializers.Serializer):
    """One company and where its identity stands. Every field is optional because callers may select columns with `values`."""

    companyId = serializers.IntegerField(required=False)
    displayName = serializers.CharField(required=False)
    primaryDomain = serializers.CharField(required=False, allow_null=True)
    countryCode = serializers.CharField(required=False, allow_null=True)
    ownerId = serializers.IntegerField(required=False, allow_null=True)
    ownerName = serializers.CharField(required=False, allow_null=True)
    identityConfidence = serializers.IntegerField(required=False, allow_null=True)
    state = serializers.ChoiceField(choices=STATES, required=False)
    candidateCount = serializers.IntegerField(required=False)
    confirmedLegalEntityId = serializers.IntegerField(required=False, allow_null=True)
    confirmedLegalName = serializers.CharField(required=False, allow_null=True)
    confirmedLei = serializers.CharField(required=False, allow_null=True)
    importFileName = serializers.CharField(required=False, allow_null=True)
    importRowNumber = serializers.IntegerField(required=False, allow_null=True)
    createdAt = serializers.DateTimeField(required=False)


class AliasRowSerializer(serializers.Serializer):
    aliasId = serializers.IntegerField(required=False)
    aliasType = serializers.CharField(required=False)
    value = serializers.CharField(required=False)
    verificationStatus = serializers.CharField(required=False)
    confidence = serializers.IntegerField(required=False, allow_null=True)
    evidenceClaimCount = serializers.IntegerField(required=False)
    createdAt = serializers.DateTimeField(required=False)


class RelationshipRowSerializer(serializers.Serializer):
    relationshipId = serializers.IntegerField(required=False)
    direction = serializers.ChoiceField(choices=["OUTGOING", "INCOMING"], required=False)
    relationshipType = serializers.CharField(required=False)
    companyId = serializers.IntegerField(required=False)
    companyName = serializers.CharField(required=False)
    relatedCompanyId = serializers.IntegerField(required=False, allow_null=True)
    relatedCompanyName = serializers.CharField(required=False, allow_null=True)
    relatedName = serializers.CharField(required=False, allow_blank=True)
    channelScope = serializers.CharField(required=False, allow_null=True)
    geography = serializers.CharField(required=False, allow_null=True)
    verificationStatus = serializers.CharField(required=False)
    confidence = serializers.IntegerField(required=False, allow_null=True)
    evidenceClaimCount = serializers.IntegerField(required=False)
    createdAt = serializers.DateTimeField(required=False)


class ResolutionPageSerializer(PageSerializer):
    data = ResolutionRowSerializer(many=True)


class ResolutionListResponseSerializer(EnvelopeSerializer):
    data = ResolutionPageSerializer()


class AliasPageSerializer(PageSerializer):
    data = AliasRowSerializer(many=True)


class AliasListResponseSerializer(EnvelopeSerializer):
    data = AliasPageSerializer()


class RelationshipPageSerializer(PageSerializer):
    data = RelationshipRowSerializer(many=True)


class RelationshipListResponseSerializer(EnvelopeSerializer):
    data = RelationshipPageSerializer()
