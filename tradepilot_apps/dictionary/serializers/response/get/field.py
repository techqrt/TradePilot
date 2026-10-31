from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class FieldSerializer(serializers.Serializer):
    """A dictionary field as the API returns it. Every field is optional because callers may select columns with `values`."""

    fieldDefinitionId = serializers.IntegerField(required=False)
    fieldKey = serializers.CharField(required=False)
    label = serializers.CharField(required=False)
    module = serializers.CharField(required=False)
    uiGroup = serializers.CharField(required=False, allow_null=True)
    dataType = serializers.CharField(required=False)
    cardinality = serializers.CharField(required=False)
    enumValues = serializers.JSONField(required=False, allow_null=True)
    ownerType = serializers.CharField(required=False)
    allowUserEntry = serializers.BooleanField(required=False)
    isRequiredForStop = serializers.BooleanField(required=False)
    requiredConfidence = serializers.IntegerField(required=False, allow_null=True)
    minSourceCategories = serializers.IntegerField(required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    dictionaryStatus = serializers.CharField(required=False)
    version = serializers.IntegerField(required=False)
    sortOrder = serializers.IntegerField(required=False)
    approvedById = serializers.IntegerField(required=False, allow_null=True)
    approvedAt = serializers.DateTimeField(required=False, allow_null=True)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class FieldResponseSerializer(EnvelopeSerializer):
    data = FieldSerializer()
