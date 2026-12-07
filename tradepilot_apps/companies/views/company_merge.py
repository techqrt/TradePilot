import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.company_merge import PreviewMerge
from tradepilot_apps.companies.dataclasses.request.update.company_merge import MergeCompanies
from tradepilot_apps.companies.serializers.response.get.company_merge import CompanyMergeResponseSerializer
from tradepilot_apps.companies.services.merge import CompanyMerge
from tradepilot_apps.companies.utils import MergeUtils

logger = logging.getLogger(__name__)


class CompanyMergeView:
    """Logs ids and counts only, never company names."""

    def __init__(self) -> None:
        self.data_preview = "Merge previewed"
        self.data_merge = "Companies merged"

    @Common(response_handler=CompanyMergeResponseSerializer).exception_handler
    def preview_extract(self, params: PreviewMerge) -> Response:
        summary = CompanyMerge.preview(params.survivor_id, params.duplicate_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_preview, data=MergeUtils().mapper([summary])[0]))

    @Common(response_handler=CompanyMergeResponseSerializer).exception_handler
    def merge_extract(self, params: MergeCompanies) -> Response:
        summary = CompanyMerge.merge(params.survivor_id, params.duplicate_id)
        logger.info("Companies merged: survivor_id=%s duplicate_id=%s contacts=%s notes=%s follow_ups=%s by user_id=%s",
                    params.survivor_id, params.duplicate_id, summary["contacts_moving"], summary["notes_moving"],
                    summary["follow_ups_moving"], params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_merge, data=MergeUtils().mapper([summary])[0]))
