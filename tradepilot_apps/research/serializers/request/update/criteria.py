from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.serializers.fields import StrictCharField
from tradepilot_apps.research.dataclasses.request.update.criteria import UpdateCriteria
from tradepilot_apps.research.serializers.request.create.criteria import CriteriaFieldsSerializer


class UpdateCriteriaSerializer(CriteriaFieldsSerializer):
    """Send only what changes. Runs that already happened keep the choices they used."""

    criteria_id = serializers.IntegerField(min_value=1)
    name = StrictCharField(max_length=150, required=False)
    questions = serializers.ListField(child=serializers.CharField(max_length=50), max_length=50, required=False)
    sources = serializers.ListField(child=serializers.CharField(max_length=50), max_length=20, required=False)

    def validate(self, attrs: dict) -> dict:
        if set(attrs) == {"criteria_id"}:
            raise serializers.ValidationError({"non_field_errors": [Constants.nothing_to_update]})
        return attrs

    def create(self, validated_data: dict) -> UpdateCriteria:
        fields = dict(validated_data)
        return UpdateCriteria(criteria_id=fields.pop("criteria_id"), fields=fields)
