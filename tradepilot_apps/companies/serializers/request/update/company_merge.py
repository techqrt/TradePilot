from rest_framework import serializers

from tradepilot_apps.companies.dataclasses.request.update.company_merge import MergeCompanies


class MergeCompaniesSerializer(serializers.Serializer):
    survivor_id = serializers.IntegerField(min_value=1)
    duplicate_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> MergeCompanies:
        return MergeCompanies(**validated_data)
