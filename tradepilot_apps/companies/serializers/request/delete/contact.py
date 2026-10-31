from rest_framework import serializers

from tradepilot_apps.companies.dataclasses.request.delete.contact import DeleteContact


class DeleteContactSerializer(serializers.Serializer):
    contact_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> DeleteContact:
        return DeleteContact(**validated_data)
