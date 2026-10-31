from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.notes_actions.dataclasses.request.get.engagement import GetEngagement
from tradepilot_apps.notes_actions.serializers.response.get.engagement import EngagementResponseSerializer
from tradepilot_apps.notes_actions.services.engagement import EngagementSummary


class EngagementView:
    """The engagement summary is computed on every read and never stored; there is nothing to write."""

    def __init__(self) -> None:
        self.data_get = "Engagement summary fetched"

    @Common(response_handler=EngagementResponseSerializer).exception_handler
    def get_extract(self, params: GetEngagement) -> Response:
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get, data=EngagementSummary.for_company(params.company_id)),
        )
