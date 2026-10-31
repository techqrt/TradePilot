from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.notes_actions.dataclasses.request.get.timeline import GetTimeline
from tradepilot_apps.notes_actions.serializers.response.get_all.timeline import TimelineListResponseSerializer
from tradepilot_apps.notes_actions.services.timeline import Timeline


class TimelineView:
    """The merged history of a company or a contact. Read-only. Note bodies are personal data and are returned to
    signed-in users like in the notes API; nothing here is logged."""

    def __init__(self) -> None:
        self.data_get_all = "Timeline fetched"

    @Common(response_handler=TimelineListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetTimeline) -> Response:
        page = Timeline.page(
            company_id=params.company_id, contact_id=params.contact_id, kind=params.kind, from_date=params.from_date,
            to_date=params.to_date, descending=params.is_descending, page_num=params.page_num, limit=params.limit,
        )
        data = Utils.add_page_parameter(
            page["items"], params.page_num, page["totalPage"], params.present_url, total_count=page["totalCount"]
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=data))
