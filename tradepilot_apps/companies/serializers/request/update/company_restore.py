from rest_framework import serializers

from tradepilot_apps.companies.dataclasses.request.update.company_restore import RestoreCompany


class RestoreCompanySerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> RestoreCompany:
        return RestoreCompany(**validated_data)
