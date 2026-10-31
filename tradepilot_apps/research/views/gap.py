from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.dataclasses.request.get.gap import GetAllGaps
from tradepilot_apps.research.models import ResearchGap
from tradepilot_apps.research.serializers.response.get_all.gap import GapListResponseSerializer
from tradepilot_apps.research.utils import GapUtils


class GapView:
    """The Research Gap List is read-only over HTTP; gaps are written by research and intake, not by a request."""

    def __init__(self) -> None:
        self.data_get_all = "Research gaps fetched"

    @Common(response_handler=GapListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllGaps) -> Response:
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        mapper = GapUtils(columns_required=params.values_list)
        rows = ResearchGap.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            search_key=params.search_key,
            named_filters=params.named_filters,
        )
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)),
        )
