from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ImportBatchSerializer(serializers.Serializer):
    """One uploaded file. Every field is optional because callers may select columns with `values`."""

    batchId = serializers.IntegerField(required=False)
    fileName = serializers.CharField(required=False)
    rowCount = serializers.IntegerField(required=False)
    status = serializers.CharField(required=False)
    columns = serializers.ListField(child=serializers.CharField(), required=False)
    mapping = serializers.DictField(child=serializers.CharField(), required=False)
    suggestedMapping = serializers.DictField(child=serializers.CharField(), required=False)
    importedCount = serializers.IntegerField(required=False)
    skippedCount = serializers.IntegerField(required=False)
    failedCount = serializers.IntegerField(required=False)
    createdById = serializers.IntegerField(required=False)
    createdByName = serializers.CharField(required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class ImportBatchResponseSerializer(EnvelopeSerializer):
    data = ImportBatchSerializer()
