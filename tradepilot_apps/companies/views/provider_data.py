from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.provider_data import GetProviderData
from tradepilot_apps.companies.serializers.response.get.provider_data import ProviderDataResponseSerializer
from tradepilot_apps.companies.services.provider_data import ProviderDataRead


class ProviderDataView:
    def __init__(self) -> None:
        self.data_get = "Provider data fetched"

    @Common(response_handler=ProviderDataResponseSerializer).exception_handler
    def get_extract(self, params: GetProviderData) -> Response:
        data = ProviderDataRead.for_company(params.company_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=data))
