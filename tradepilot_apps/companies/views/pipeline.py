from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.pipeline import GetAllPipeline, GetPipelineSummary
from tradepilot_apps.companies.serializers.response.get.pipeline import PipelineSummaryResponseSerializer
from tradepilot_apps.companies.serializers.response.get_all.pipeline import PipelineListResponseSerializer
from tradepilot_apps.companies.services.pipeline import SORTABLE, Pipeline
from tradepilot_apps.companies.utils import PipelineUtils


class PipelineView:
    def __init__(self) -> None:
        self.data_get_all = "Pipeline fetched"
        self.data_summary = "Pipeline summary fetched"

    @Common(response_handler=PipelineListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllPipeline) -> Response:
        mapper = PipelineUtils(columns_required=params.values_list)
        if params.filter_key:
            raise ValidationErrors([{"filter_key": [f"{Constants.invalid_column}: {params.filter_key}. {Constants.filter_pair_not_supported}"]}])
        column = mapper.db_column_for(params.sort_by) if params.sort_by else "display_name"
        if column not in SORTABLE:
            raise ValidationErrors([{"sort_by": [f"{Constants.sort_not_supported} {params.sort_by}"]}])
        rows = Pipeline.rows(
            search_key=params.search_key, from_date=params.from_date, to_date=params.to_date, named_filters=params.named_filters,
            stage=params.stage, sort_column=column, descending=params.is_descending,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @Common(response_handler=PipelineSummaryResponseSerializer).exception_handler
    def summary_extract(self, params: GetPipelineSummary) -> Response:
        data = Pipeline.summary(search_key=params.search_key, named_filters=params.named_filters)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_summary, data=data))
