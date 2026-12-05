from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.intake.serializers.response.get.import_batch import ImportBatchSerializer


class ImportRowErrorSerializer(serializers.Serializer):
    field = serializers.CharField(allow_null=True)
    message = serializers.CharField()


class ImportRowDuplicateSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=["SAME_WEBSITE", "SAME_NAME_AND_COUNTRY"])
    companyId = serializers.IntegerField(allow_null=True)
    rowNumber = serializers.IntegerField(allow_null=True)


class ImportRowSerializer(serializers.Serializer):
    """One row of a file. Every field is optional because callers may select columns with `values`."""

    rowId = serializers.IntegerField(required=False)
    rowNumber = serializers.IntegerField(required=False, allow_null=True)
    state = serializers.CharField(required=False)
    values = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)
    errors = ImportRowErrorSerializer(many=True, required=False)
    duplicate = ImportRowDuplicateSerializer(required=False, allow_null=True)
    companyId = serializers.IntegerField(required=False, allow_null=True)


class ImportBatchPageSerializer(PageSerializer):
    data = ImportBatchSerializer(many=True)


class ImportBatchListResponseSerializer(EnvelopeSerializer):
    data = ImportBatchPageSerializer()


class ImportRowPageSerializer(PageSerializer):
    data = ImportRowSerializer(many=True)


class ImportRowListResponseSerializer(EnvelopeSerializer):
    data = ImportRowPageSerializer()
