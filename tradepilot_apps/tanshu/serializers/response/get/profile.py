from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class TanshuProfileSerializer(serializers.Serializer):
    """What Tanshu says about itself. Everything is empty or null until it is first saved."""

    companyName = serializers.CharField(required=False, allow_null=True)
    website = serializers.CharField(required=False, allow_null=True)
    overview = serializers.CharField(required=False, allow_blank=True)
    targetCustomerTypes = serializers.ListField(child=serializers.CharField(), required=False)
    targetMarkets = serializers.ListField(child=serializers.CharField(), required=False)
    salesStrengths = serializers.CharField(required=False, allow_blank=True)
    sourcingStrengths = serializers.CharField(required=False, allow_blank=True)
    updatedByName = serializers.CharField(required=False, allow_null=True)
    updatedAt = serializers.DateTimeField(required=False, allow_null=True)


class TanshuProfileResponseSerializer(EnvelopeSerializer):
    data = TanshuProfileSerializer()
