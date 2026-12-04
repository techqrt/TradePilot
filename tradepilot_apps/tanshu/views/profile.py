import logging

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.tanshu.dataclasses.request.get.capability import GetProfile
from tradepilot_apps.tanshu.dataclasses.request.update.capability import UpdateProfile
from tradepilot_apps.tanshu.models import TanshuProfile
from tradepilot_apps.tanshu.serializers.response.get.profile import TanshuProfileResponseSerializer
from tradepilot_apps.tanshu.utils import ProfileUtils

logger = logging.getLogger(__name__)

EMPTY = {"companyName": None, "website": None, "overview": "", "targetCustomerTypes": [], "targetMarkets": [], "salesStrengths": "",
         "sourcingStrengths": "", "updatedByName": None, "updatedAt": None}


class ProfileView:
    def __init__(self) -> None:
        self.data_get = "Tanshu profile fetched"
        self.data_update = "Tanshu profile saved"

    @Common(response_handler=TanshuProfileResponseSerializer).exception_handler
    def get_extract(self, params: GetProfile) -> Response:
        mapper = ProfileUtils(columns_required=params.values_list)
        row = TanshuProfile.get(mapper.db_columns)
        data = mapper.mapper([row])[0] if row else {name: EMPTY[name] for name in (mapper.mapped_columns_name[c] for c in mapper.db_columns)}
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=data))

    @Common(response_handler=TanshuProfileResponseSerializer).exception_handler
    def update_extract(self, params: UpdateProfile) -> Response:
        with transaction.atomic():
            TanshuProfile.save_fields(params.fields, params.user_id)
        logger.info("Tanshu profile saved: fields=%s by user_id=%s", sorted(params.fields), params.user_id)
        mapper = ProfileUtils()
        row = mapper.mapper([TanshuProfile.get(mapper.db_columns)])[0]
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_update, data=row))
