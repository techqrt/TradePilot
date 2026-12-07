from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class SearchCompanySerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    displayName = serializers.CharField()
    primaryDomain = serializers.CharField(allow_null=True)
    countryCode = serializers.CharField(allow_null=True)


class SearchContactSerializer(serializers.Serializer):
    contactId = serializers.IntegerField()
    fullName = serializers.CharField()
    jobTitle = serializers.CharField(allow_null=True)
    email = serializers.CharField(allow_null=True)
    companyId = serializers.IntegerField()
    companyName = serializers.CharField()


class SearchCompaniesSerializer(serializers.Serializer):
    totalCount = serializers.IntegerField(help_text="How many companies matched in all")
    items = SearchCompanySerializer(many=True)


class SearchContactsSerializer(serializers.Serializer):
    totalCount = serializers.IntegerField(help_text="How many contacts matched in all")
    items = SearchContactSerializer(many=True)


class SearchSerializer(serializers.Serializer):
    companies = SearchCompaniesSerializer()
    contacts = SearchContactsSerializer()


class SearchResponseSerializer(EnvelopeSerializer):
    data = SearchSerializer()
