import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.dataclasses.request.get.gap import GetAllGaps
from tradepilot_apps.research.dataclasses.request.update.gap import CloseGap
from tradepilot_apps.research.models import ResearchGap
from tradepilot_apps.research.serializers.response.get.gap import GapResponseSerializer
from tradepilot_apps.research.serializers.response.get_all.gap import GapListResponseSerializer
from tradepilot_apps.research.utils import GapUtils

logger = logging.getLogger(__name__)


class GapView:
    """Gaps are opened by research and intake. A person can only close one, set it aside or open it again, with a
    reason that is never logged."""

    def __init__(self) -> None:
        self.data_get_all = "Research gaps fetched"
        self.data_close = "Research gap updated"

    @Common(response_handler=GapResponseSerializer).exception_handler
    def close_extract(self, params: CloseGap) -> Response:
        gap = ResearchGap.get(params.gap_id, ["company__created_by_id", "company__owner_id"])
        if gap is None:
            raise NotFoundError(Constants.gap_not_found)
        assert_can_edit(params.user_id, gap["company__created_by_id"], gap["company__owner_id"])
        ResearchGap.decide(params.gap_id, params.status, User.get_active(params.user_id), params.note)
        logger.info("Research gap updated: gap_id=%s to=%s by user_id=%s", params.gap_id, params.status, params.user_id)
        mapper = GapUtils()
        row = ResearchGap.get(params.gap_id, mapper.db_columns)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_close, data=mapper.mapper([row])[0])
        )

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
