from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.identity import GetCompanyIdentity
from tradepilot_apps.companies.serializers.response.get.identity import CompanyIdentityResponseSerializer
from tradepilot_apps.companies.services.identity import CompanyIdentity


class IdentityView:
    def __init__(self) -> None:
        self.data_get = "Company identity fetched"

    @Common(response_handler=CompanyIdentityResponseSerializer).exception_handler
    def get_extract(self, params: GetCompanyIdentity) -> Response:
        data = CompanyIdentity.for_company(params.company_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=data))
