from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.research.dataclasses.request.get.company_overview import GetCompanyOverview
from tradepilot_apps.research.serializers.response.get.company_overview import BriefResponseSerializer, CoverageResponseSerializer
from tradepilot_apps.research.services.company_brief import CompanyBrief
from tradepilot_apps.research.services.company_coverage import CompanyCoverage


class CompanyOverviewView:
    """Read-only company page blocks built from stored data: the opportunity brief and the source coverage."""

    @Common(response_handler=BriefResponseSerializer).exception_handler
    def brief_extract(self, params: GetCompanyOverview) -> Response:
        return Response(status=status.HTTP_200_OK,
                        data=Utils.success_response_data(message="Brief fetched", data=CompanyBrief.for_company(params.company_id)))

    @Common(response_handler=CoverageResponseSerializer).exception_handler
    def coverage_extract(self, params: GetCompanyOverview) -> Response:
        return Response(status=status.HTTP_200_OK,
                        data=Utils.success_response_data(message="Coverage fetched", data=CompanyCoverage.for_company(params.company_id)))
