import logging

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.research.dataclasses.request.create.criteria import CreateCriteria
from tradepilot_apps.research.dataclasses.request.delete.criteria import DeleteCriteria
from tradepilot_apps.research.dataclasses.request.get.criteria import GetAllCriteria, GetCriteria, GetCriteriaOptions
from tradepilot_apps.research.dataclasses.request.update.criteria import UpdateCriteria
from tradepilot_apps.research.models import ResearchCriteria
from tradepilot_apps.research.serializers.response.get.criteria import CriteriaOptionsResponseSerializer, CriteriaResponseSerializer
from tradepilot_apps.research.serializers.response.get_all.criteria import CriteriaListResponseSerializer
from tradepilot_apps.research.services.criteria_options import CriteriaOptions
from tradepilot_apps.research.utils import CriteriaUtils

logger = logging.getLogger(__name__)


class CriteriaView:
    """Saved research criteria. Logs ids only: the name is free text a person typed."""

    def __init__(self) -> None:
        self.data_create = "Research criteria created"
        self.data_update = "Research criteria updated"
        self.data_delete = "Research criteria deleted"
        self.data_get = "Research criteria fetched"
        self.data_get_all = "Research criteria fetched"
        self.data_options = "Research criteria options fetched"

    @Common(response_handler=CriteriaResponseSerializer).exception_handler
    def create_extract(self, params: CreateCriteria) -> Response:
        with transaction.atomic():
            criteria = ResearchCriteria.create(
                params.name, params.user_id, questions=params.questions, sources=params.sources, **params.optional_fields
            )
        logger.info("Research criteria created: criteria_id=%s by user_id=%s", criteria.pk, params.user_id)
        return Response(status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=self._row(criteria.pk)))

    @Common(response_handler=CriteriaResponseSerializer).exception_handler
    def update_extract(self, params: UpdateCriteria) -> Response:
        with transaction.atomic():
            ResearchCriteria.update(params.criteria_id, params.fields, User.get_active(params.user_id))
        logger.info("Research criteria updated: criteria_id=%s fields=%s by user_id=%s", params.criteria_id, sorted(params.fields), params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_update, data=self._row(params.criteria_id)))

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def delete_extract(self, params: DeleteCriteria) -> Response:
        with transaction.atomic():
            ResearchCriteria.remove(params.criteria_id, User.get_active(params.user_id))
        logger.info("Research criteria deactivated: criteria_id=%s by user_id=%s", params.criteria_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_delete))

    @Common(response_handler=CriteriaResponseSerializer).exception_handler
    def get_extract(self, params: GetCriteria) -> Response:
        mapper = CriteriaUtils(columns_required=params.values_list)
        row = ResearchCriteria.get(params.criteria_id, mapper.db_columns)
        if row is None:
            raise NotFoundError(Constants.criteria_not_found)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=mapper.mapper([row])[0]))

    @Common(response_handler=CriteriaListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllCriteria) -> Response:
        mapper = CriteriaUtils(columns_required=params.values_list)
        rows = ResearchCriteria.get_all(
            values=mapper.db_columns, ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key), filter_value=params.filter_value, search_key=params.search_key,
            from_date=params.from_date, to_date=params.to_date, named_filters=params.named_filters,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @Common(response_handler=CriteriaOptionsResponseSerializer).exception_handler
    def options_extract(self, params: GetCriteriaOptions) -> Response:
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_options, data=CriteriaOptions.get()))

    @staticmethod
    def _row(criteria_id: int) -> dict:
        mapper = CriteriaUtils()
        return mapper.mapper([ResearchCriteria.get(criteria_id, mapper.db_columns)])[0]
