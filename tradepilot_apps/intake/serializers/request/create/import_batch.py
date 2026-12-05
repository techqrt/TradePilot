from rest_framework import serializers

from tradepilot_apps.intake.dataclasses.request.create.import_batch import CreateImport


class CreateImportSerializer(serializers.Serializer):
    """The type, size and contents of the file are checked when it is read."""

    file = serializers.FileField()

    def create(self, validated_data: dict) -> CreateImport:
        return CreateImport(**validated_data)
