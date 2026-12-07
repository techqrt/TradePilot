from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.search import GetSearch
from tradepilot_apps.companies.serializers.response.get.search import SearchResponseSerializer
from tradepilot_apps.companies.services.search import GlobalSearch


class SearchView:
    def __init__(self) -> None:
        self.data_get = "Search done"

    @Common(response_handler=SearchResponseSerializer).exception_handler
    def get_extract(self, params: GetSearch) -> Response:
        data = GlobalSearch.find(params.search_key, params.limit)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=data))
