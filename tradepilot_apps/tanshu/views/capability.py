import logging

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.tanshu.dataclasses.request.create.capability import CreateCapability
from tradepilot_apps.tanshu.dataclasses.request.delete.capability import DeleteCapability
from tradepilot_apps.tanshu.dataclasses.request.get.capability import GetAllCapabilities, GetCapability
from tradepilot_apps.tanshu.dataclasses.request.update.capability import UpdateCapability
from tradepilot_apps.tanshu.models import TanshuCapability
from tradepilot_apps.tanshu.serializers.response.get.capability import CapabilityResponseSerializer
from tradepilot_apps.tanshu.serializers.response.get_all.capability import CapabilityListResponseSerializer
from tradepilot_apps.tanshu.utils import CapabilityUtils

logger = logging.getLogger(__name__)


class CapabilityView:
    """Logs ids only: what Tanshu makes and what it charges are internal."""

    def __init__(self) -> None:
        self.data_create = "Capability created"
        self.data_update = "Capability updated"
        self.data_delete = "Capability deleted"
        self.data_get = "Capability fetched"
        self.data_get_all = "Capabilities fetched"

    @Common(response_handler=CapabilityResponseSerializer).exception_handler
    def create_extract(self, params: CreateCapability) -> Response:
        with transaction.atomic():
            capability = TanshuCapability.create(params.category, params.product_name, params.user_id, **params.optional_fields)
        logger.info("Capability created: capability_id=%s by user_id=%s", capability.pk, params.user_id)
        return Response(status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=self._row(capability.pk)))

    @Common(response_handler=CapabilityResponseSerializer).exception_handler
    def update_extract(self, params: UpdateCapability) -> Response:
        with transaction.atomic():
            TanshuCapability.update(params.capability_id, params.fields)
        logger.info("Capability updated: capability_id=%s fields=%s by user_id=%s", params.capability_id, sorted(params.fields), params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_update, data=self._row(params.capability_id)))

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def delete_extract(self, params: DeleteCapability) -> Response:
        with transaction.atomic():
            TanshuCapability.remove(params.capability_id)
        logger.info("Capability deactivated: capability_id=%s by user_id=%s", params.capability_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_delete))

    @Common(response_handler=CapabilityResponseSerializer).exception_handler
    def get_extract(self, params: GetCapability) -> Response:
        mapper = CapabilityUtils(columns_required=params.values_list)
        row = TanshuCapability.get(params.capability_id, mapper.db_columns)
        if row is None:
            raise NotFoundError(Constants.capability_not_found)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=mapper.mapper([row])[0]))

    @Common(response_handler=CapabilityListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllCapabilities) -> Response:
        mapper = CapabilityUtils(columns_required=params.values_list)
        rows = TanshuCapability.get_all(
            values=mapper.db_columns, ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key), filter_value=params.filter_value, search_key=params.search_key,
            from_date=params.from_date, to_date=params.to_date, named_filters=params.named_filters,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @staticmethod
    def _row(capability_id: int) -> dict:
        mapper = CapabilityUtils()
        return mapper.mapper([TanshuCapability.get(capability_id, mapper.db_columns)])[0]
