from rest_framework import serializers

from tradepilot_apps.research.dataclasses.request.delete.criteria import DeleteCriteria


class DeleteCriteriaSerializer(serializers.Serializer):
    criteria_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> DeleteCriteria:
        return DeleteCriteria(**validated_data)
