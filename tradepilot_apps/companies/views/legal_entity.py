from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.legal_entity import GetCompanyLegalEntities, GetRegistryData
from tradepilot_apps.companies.serializers.response.get.legal_entity import LegalEntitiesResponseSerializer, RegistryDataResponseSerializer
from tradepilot_apps.companies.services.legal_entities import LegalEntityRead


class LegalEntityView:
    def __init__(self) -> None:
        self.data_get = "Legal entities fetched"
        self.data_data = "Registry data fetched"
        self.data_no_data = "Registry data not found"

    @Common(response_handler=LegalEntitiesResponseSerializer).exception_handler
    def get_extract(self, params: GetCompanyLegalEntities) -> Response:
        data = LegalEntityRead.for_company(params.company_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=data))

    @Common(response_handler=RegistryDataResponseSerializer).exception_handler
    def data_extract(self, params: GetRegistryData) -> Response:
        data = LegalEntityRead.page(params.company_id, params.legal_entity_id, params.dataset, params.page)
        if data is None:
            raise NotFoundError(self.data_no_data)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_data, data=data))
