from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ProviderRecordSerializer(serializers.Serializer):
    provider = serializers.CharField()
    dataset = serializers.CharField()
    fetchedAt = serializers.DateTimeField()
    payload = serializers.JSONField(allow_null=True, help_text="The provider's response exactly as received")


class ProviderDataSerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    records = ProviderRecordSerializer(many=True)


class ProviderDataResponseSerializer(EnvelopeSerializer):
    data = ProviderDataSerializer()
