from rest_framework import serializers

from tradepilot_apps.companies.dataclasses.request.delete.company import DeleteCompany


class DeleteCompanySerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> DeleteCompany:
        return DeleteCompany(**validated_data)
