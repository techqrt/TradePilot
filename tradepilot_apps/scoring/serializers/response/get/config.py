from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ConfigSerializer(serializers.Serializer):
    """One scoring config. Every field is optional because callers may select columns with `values`."""

    configId = serializers.IntegerField(required=False)
    version = serializers.IntegerField(required=False)
    status = serializers.CharField(required=False)
    weights = serializers.JSONField(required=False, help_text="One weight per score dimension, adding up to 100")
    formulaDescription = serializers.CharField(required=False, allow_blank=True)
    priorityThresholds = serializers.JSONField(required=False, allow_null=True, help_text="{HIGH, MEDIUM}: lowest overall score of each tier")
    minimumDataRules = serializers.JSONField(required=False, allow_null=True)
    approvedById = serializers.IntegerField(required=False, allow_null=True)
    approvedByName = serializers.CharField(required=False, allow_null=True)
    approvedAt = serializers.DateTimeField(required=False, allow_null=True)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class ConfigResponseSerializer(EnvelopeSerializer):
    data = ConfigSerializer()
