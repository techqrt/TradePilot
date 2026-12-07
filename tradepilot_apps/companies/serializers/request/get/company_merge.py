from rest_framework import serializers

from tradepilot_apps.companies.dataclasses.request.get.company_merge import PreviewMerge


class PreviewMergeSerializer(serializers.Serializer):
    survivor_id = serializers.IntegerField(min_value=1)
    duplicate_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> PreviewMerge:
        return PreviewMerge(**validated_data)
