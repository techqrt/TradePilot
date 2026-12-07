from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ContactSerializer(serializers.Serializer):
    """The contact as the API returns it. Every field is optional because callers may select columns with `values`."""

    contactId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    companyName = serializers.CharField(required=False)
    companyCountryCode = serializers.CharField(required=False, allow_null=True)
    companyOwnerName = serializers.CharField(required=False, allow_null=True)
    fullName = serializers.CharField(required=False)
    jobTitle = serializers.CharField(required=False, allow_null=True)
    seniority = serializers.CharField(required=False, allow_null=True)
    department = serializers.CharField(required=False, allow_null=True)
    buyingRole = serializers.CharField(required=False, allow_null=True)
    influenceLevel = serializers.CharField(required=False, allow_null=True)
    email = serializers.CharField(required=False, allow_null=True)
    phone = serializers.CharField(required=False, allow_null=True)
    linkedinUrl = serializers.CharField(required=False, allow_null=True)
    preferredChannel = serializers.CharField(required=False, allow_null=True)
    dataOrigin = serializers.CharField(required=False)
    externalRef = serializers.CharField(required=False, allow_null=True)
    doNotContact = serializers.BooleanField(required=False)
    verificationStatus = serializers.CharField(required=False)
    confidence = serializers.IntegerField(required=False, allow_null=True)
    lastVerifiedAt = serializers.DateTimeField(required=False, allow_null=True)
    createdById = serializers.IntegerField(required=False)
    createdByName = serializers.CharField(required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class ContactResponseSerializer(EnvelopeSerializer):
    data = ContactSerializer()
