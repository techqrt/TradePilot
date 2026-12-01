from rest_framework import serializers

from tradepilot_apps.scoring.dataclasses.request.create.score import CreateScore


class CreateScoreSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> CreateScore:
        return CreateScore(**validated_data)
