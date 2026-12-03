from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class RegistryDatasetSerializer(serializers.Serializer):
    dataset = serializers.CharField()
    pages = serializers.IntegerField()
    rowsStored = serializers.IntegerField()
    totalRows = serializers.IntegerField(allow_null=True)
    isComplete = serializers.BooleanField()
    fetchedAt = serializers.DateTimeField()


class ParentLinkSerializer(serializers.Serializer):
    relationshipType = serializers.CharField()
    legalEntityId = serializers.IntegerField()
    lei = serializers.CharField(allow_null=True)
    legalName = serializers.CharField()


class LegalEntityLinkSerializer(serializers.Serializer):
    legalEntityId = serializers.IntegerField()
    linkType = serializers.CharField()
    lei = serializers.CharField(allow_null=True)
    legalName = serializers.CharField()
    jurisdiction = serializers.CharField()
    registrationNumber = serializers.CharField(allow_null=True)
    registryName = serializers.CharField(allow_null=True)
    legalForm = serializers.CharField(allow_null=True)
    entityStatus = serializers.CharField()
    registeredAddress = serializers.CharField(allow_null=True)
    verificationStatus = serializers.CharField()
    parents = ParentLinkSerializer(many=True)
    datasets = RegistryDatasetSerializer(many=True)


class LegalEntitiesSerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    legalEntities = LegalEntityLinkSerializer(many=True)


class LegalEntitiesResponseSerializer(EnvelopeSerializer):
    data = LegalEntitiesSerializer()


class RegistryDataSerializer(serializers.Serializer):
    legalEntityId = serializers.IntegerField()
    dataset = serializers.CharField()
    page = serializers.IntegerField()
    pages = serializers.IntegerField()
    totalRows = serializers.IntegerField(allow_null=True)
    sourceUrl = serializers.CharField()
    fetchedAt = serializers.DateTimeField()
    payload = serializers.JSONField(allow_null=True, help_text="GLEIF's response exactly as received")


class RegistryDataResponseSerializer(EnvelopeSerializer):
    data = RegistryDataSerializer()
