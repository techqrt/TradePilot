from rest_framework import serializers

from tradepilot_apps.scoring.dataclasses.request.create.fit_score import CreateFitScore


class CreateFitScoreSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> CreateFitScore:
        return CreateFitScore(**validated_data)
