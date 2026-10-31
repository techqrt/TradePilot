from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.dictionary.dataclasses.request.get.field import GetAllFields, GetField
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.dictionary.serializers.response.get.field import FieldResponseSerializer
from tradepilot_apps.dictionary.serializers.response.get_all.field import FieldListResponseSerializer
from tradepilot_apps.dictionary.utils import FieldUtils


class FieldView:
    """The data dictionary is read-only over HTTP. Approving a row stays an ADMIN action in the admin site."""

    def __init__(self) -> None:
        self.data_get = "Field fetched"
        self.data_get_all = "Fields fetched"
        self.data_no_match = "Field not found"

    @Common(response_handler=FieldResponseSerializer).exception_handler
    def get_extract(self, params: GetField) -> Response:
        mapper = FieldUtils(columns_required=params.values_list)
        if params.field_definition_id is not None:
            row = FieldDefinition.get(params.field_definition_id, mapper.db_columns)
        else:
            row = FieldDefinition.get_by_key(params.field_key, mapper.db_columns)
        if row is None:
            raise NotFoundError(self.data_no_match)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=mapper.mapper([row])[0])
        )

    @Common(response_handler=FieldListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllFields) -> Response:
        mapper = FieldUtils(columns_required=params.values_list)
        rows = FieldDefinition.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            search_key=params.search_key,
            named_filters=params.named_filters,
        )
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)),
        )
