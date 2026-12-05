from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictCharField
from tradepilot_apps.intake.dataclasses.request.update.import_batch import RunImport, UpdateImportMapping
from tradepilot_apps.intake.services.file_reader import MAX_ROWS


class UpdateImportMappingSerializer(serializers.Serializer):
    batch_id = serializers.IntegerField(min_value=1)
    mapping = serializers.DictField(child=StrictCharField(max_length=120, allow_blank=True, allow_null=True), allow_empty=False)

    def create(self, validated_data: dict) -> UpdateImportMapping:
        return UpdateImportMapping(**validated_data)


class RunImportSerializer(serializers.Serializer):
    batch_id = serializers.IntegerField(min_value=1)
    include_duplicate_rows = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, max_length=MAX_ROWS)

    def create(self, validated_data: dict) -> RunImport:
        return RunImport(**validated_data)
