from rest_framework import serializers

from tradepilot_apps.intake.dataclasses.request.delete.import_batch import DeleteImport


class DeleteImportSerializer(serializers.Serializer):
    batch_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> DeleteImport:
        return DeleteImport(**validated_data)
