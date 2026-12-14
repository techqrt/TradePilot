from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.companies.dataclasses.request.get.workflow import GetWorkflow


class GetWorkflowSerializer(GetSerializer):
    def create(self, validated_data: dict) -> GetWorkflow:
        return GetWorkflow(**validated_data)
