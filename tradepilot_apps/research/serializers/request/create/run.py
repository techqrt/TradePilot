from rest_framework import serializers

from tradepilot_apps.research.dataclasses.request.create.run import CreateRun


class CreateRunSerializer(serializers.Serializer):
    """Ask for one research pass on a company. `identity_override_reason` lets the run go on to the next steps although the
    identity is below the threshold (one website alone can never reach it); it is kept on the run."""

    company_id = serializers.IntegerField(min_value=1)
    identity_override_reason = serializers.CharField(max_length=1000, required=False, allow_null=True, default=None)

    def create(self, validated_data: dict) -> CreateRun:
        return CreateRun(**validated_data)
