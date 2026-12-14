from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.workflow import GetWorkflow
from tradepilot_apps.companies.serializers.response.get.workflow import WorkflowResponseSerializer
from tradepilot_apps.companies.services.workflow import Workflow


class WorkflowView:
    def __init__(self) -> None:
        self.data_get = "Workflow summary fetched"

    @Common(response_handler=WorkflowResponseSerializer).exception_handler
    def get_extract(self, params: GetWorkflow) -> Response:
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=Workflow.get(params.user_id)))
