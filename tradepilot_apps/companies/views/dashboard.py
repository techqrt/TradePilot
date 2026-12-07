from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.dashboard import GetDashboard
from tradepilot_apps.companies.serializers.response.get.dashboard import DashboardResponseSerializer
from tradepilot_apps.companies.services.dashboard import Dashboard


class DashboardView:
    def __init__(self) -> None:
        self.data_get = "Dashboard fetched"

    @Common(response_handler=DashboardResponseSerializer).exception_handler
    def get_extract(self, params: GetDashboard) -> Response:
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=Dashboard.get(params.top)))
