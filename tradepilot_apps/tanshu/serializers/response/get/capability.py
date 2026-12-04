from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class CapabilitySerializer(serializers.Serializer):
    """One thing Tanshu can supply. Every field is optional because callers may select columns with `values`."""

    capabilityId = serializers.IntegerField(required=False)
    category = serializers.CharField(required=False)
    productName = serializers.CharField(required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    materials = serializers.ListField(child=serializers.CharField(), required=False)
    moqMin = serializers.IntegerField(required=False, allow_null=True)
    moqMax = serializers.IntegerField(required=False, allow_null=True)
    priceMin = serializers.FloatField(required=False, allow_null=True)  # a number on the wire
    priceMax = serializers.FloatField(required=False, allow_null=True)  # a number on the wire
    priceCurrency = serializers.CharField(required=False, allow_null=True)
    targetMarkets = serializers.ListField(child=serializers.CharField(), required=False)
    certifications = serializers.ListField(child=serializers.CharField(), required=False)
    differentiators = serializers.CharField(required=False, allow_blank=True)
    leadTimeDays = serializers.IntegerField(required=False, allow_null=True)
    createdById = serializers.IntegerField(required=False)
    createdByName = serializers.CharField(required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class CapabilityResponseSerializer(EnvelopeSerializer):
    data = CapabilitySerializer()
