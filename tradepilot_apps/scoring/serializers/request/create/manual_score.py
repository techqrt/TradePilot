from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.models import ScoreDimension
from tradepilot_apps.common.serializers.fields import StrictCharField, StrictChoiceField
from tradepilot_apps.scoring.dataclasses.request.create.manual_score import CreateManualScore
from tradepilot_apps.scoring.models import RecommendedNextAction


class ManualComponentSerializer(serializers.Serializer):
    dimension = StrictChoiceField(choices=ScoreDimension.choices)
    value = serializers.IntegerField(min_value=0, max_value=100)
    rationale = StrictCharField(max_length=2000)


class CreateManualScoreSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(min_value=1)
    components = ManualComponentSerializer(many=True, allow_empty=False)
    recommended_product = StrictCharField(max_length=255, required=False, allow_blank=True, allow_null=True, default=None)
    recommended_next_action = StrictChoiceField(choices=RecommendedNextAction.choices, required=False, allow_blank=True, allow_null=True, default=None)
    pitch_angle = StrictCharField(max_length=2000, required=False, allow_blank=True, allow_null=True, default=None)

    def validate_components(self, components: list[dict]) -> list[dict]:
        dimensions = [component["dimension"] for component in components]
        if len(set(dimensions)) != len(dimensions):
            raise serializers.ValidationError(Constants.dimension_repeated)
        return components

    def create(self, validated_data: dict) -> CreateManualScore:
        data = dict(validated_data)
        data["components"] = {item["dimension"]: (item["value"], item["rationale"]) for item in data["components"]}
        return CreateManualScore(**data)
