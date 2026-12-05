from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer, GetAllSerializer
from tradepilot_apps.intake.dataclasses.request.get.import_batch import GetAllImportRows, GetAllImports, GetImport
from tradepilot_apps.intake.services.importer import ROW_STATES


class GetImportSerializer(GetSerializer):
    batch_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetImport:
        return GetImport(**validated_data)


class GetAllImportsSerializer(GetAllSerializer):
    dataclass_type = GetAllImports


class GetAllImportRowsSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllImportRows
    filter_names = ("state",)

    batch_id = serializers.IntegerField(min_value=1)
    state = StrictChoiceField(choices=ROW_STATES, required=False, allow_blank=True, default=None)
