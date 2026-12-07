import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.research.dataclasses.request.get.source import GetAllSources
from tradepilot_apps.research.serializers.response.get_all.source import SourceListResponseSerializer
from tradepilot_apps.research.services.sources import SourceList
from tradepilot_apps.research.utils import SourceUtils

logger = logging.getLogger(__name__)


class SourceView:
    """Read-only. A key is never read into a response: only whether one is set decides the state."""

    def __init__(self) -> None:
        self.data_get_all = "Research sources fetched"

    @Common(response_handler=SourceListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllSources) -> Response:
        mapper = SourceUtils(columns_required=params.values_list)
        if params.filter_key:
            mapper.db_column_for(params.filter_key)  # an unknown name is refused as on every list
            raise ValidationErrors([{"filter_key": [Constants.source_filter_not_supported]}])
        if params.sort_by and mapper.db_column_for(params.sort_by) != "name":
            raise ValidationErrors([{"sort_by": [f"{Constants.sort_not_supported} {params.sort_by}"]}])
        rows = SourceList.rows(state=params.state, search_key=params.search_key, descending=bool(params.sort_by) and params.is_descending)
        logger.info("Research sources listed: count=%s", len(rows))
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))
