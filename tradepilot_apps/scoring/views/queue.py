from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.scoring.dataclasses.request.get.queue import GetAllQueue, GetQueueSummary
from tradepilot_apps.scoring.serializers.response.get.queue import QueueSummaryResponseSerializer
from tradepilot_apps.scoring.serializers.response.get_all.queue import QueueListResponseSerializer
from tradepilot_apps.scoring.services.queue import SORTABLE, ScoringQueue
from tradepilot_apps.scoring.utils import QueueUtils


class QueueView:
    def __init__(self) -> None:
        self.data_get_all = "Scoring queue fetched"
        self.data_summary = "Scoring queue summary fetched"

    @Common(response_handler=QueueListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllQueue) -> Response:
        mapper = QueueUtils(columns_required=params.values_list)
        if params.filter_key:
            raise ValidationErrors([{"filter_key": [f"{Constants.invalid_column}: {params.filter_key}. {Constants.filter_pair_not_supported}"]}])
        column = mapper.db_column_for(params.sort_by) if params.sort_by else "display_name"
        if column not in SORTABLE:
            raise ValidationErrors([{"sort_by": [f"{Constants.sort_not_supported} {params.sort_by}"]}])
        rows = ScoringQueue.rows(
            search_key=params.search_key, from_date=params.from_date, to_date=params.to_date, named_filters=params.named_filters,
            category=params.category, state=params.state, sort_column=column, descending=params.is_descending,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @Common(response_handler=QueueSummaryResponseSerializer).exception_handler
    def summary_extract(self, params: GetQueueSummary) -> Response:
        data = ScoringQueue.summary(search_key=params.search_key, named_filters=params.named_filters, category=params.category)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_summary, data=data))
