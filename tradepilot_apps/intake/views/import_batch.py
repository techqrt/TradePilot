import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.permissions import MANAGER_ROLES
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.intake.dataclasses.request.create.import_batch import CreateImport
from tradepilot_apps.intake.dataclasses.request.delete.import_batch import DeleteImport
from tradepilot_apps.intake.dataclasses.request.get.import_batch import GetAllImportRows, GetAllImports, GetImport
from tradepilot_apps.intake.dataclasses.request.update.import_batch import RunImport, UpdateImportMapping
from tradepilot_apps.intake.models import ImportBatch
from tradepilot_apps.intake.serializers.response.get.import_batch import ImportBatchResponseSerializer
from tradepilot_apps.intake.serializers.response.get_all.import_batch import ImportBatchListResponseSerializer, ImportRowListResponseSerializer
from tradepilot_apps.intake.services.import_fields import suggest_mapping
from tradepilot_apps.intake.services.importer import Importer
from tradepilot_apps.intake.utils import ImportBatchUtils, ImportRowUtils

logger = logging.getLogger(__name__)


class ImportView:
    """Logs ids and counts only: file names, column names and rows can hold personal data."""

    def __init__(self) -> None:
        self.data_create = "File uploaded"
        self.data_mapping = "Mapping saved"
        self.data_run = "Import run"
        self.data_delete = "Import deleted"
        self.data_get = "Import fetched"
        self.data_get_all = "Imports fetched"
        self.data_rows = "Import rows fetched"

    @Common(response_handler=ImportBatchResponseSerializer).exception_handler
    def create_extract(self, params: CreateImport) -> Response:
        batch = Importer.upload(params.file, params.user_id)
        logger.info("Import uploaded: batch_id=%s rows=%s by user_id=%s", batch.pk, batch.row_count, params.user_id)
        return Response(status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=self._detail(batch.pk)))

    @Common(response_handler=ImportBatchResponseSerializer).exception_handler
    def update_mapping_extract(self, params: UpdateImportMapping) -> Response:
        batch = Importer.save_mapping(params.batch_id, params.mapping, params.user_id)
        logger.info("Import mapping saved: batch_id=%s fields=%s by user_id=%s", batch.pk, sorted(batch.mapping), params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_mapping, data=self._detail(batch.pk)))

    @Common(response_handler=ImportBatchResponseSerializer).exception_handler
    def run_extract(self, params: RunImport) -> Response:
        batch = Importer.run(params.batch_id, params.user_id, params.include_duplicate_rows)
        logger.info("Import run: batch_id=%s imported=%s skipped=%s failed=%s by user_id=%s",
                    batch.pk, batch.imported_count, batch.skipped_count, batch.failed_count, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_run, data=self._detail(batch.pk)))

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def delete_extract(self, params: DeleteImport) -> Response:
        Importer.delete(params.batch_id, params.user_id)
        logger.info("Import deleted: batch_id=%s by user_id=%s", params.batch_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_delete))

    @Common(response_handler=ImportBatchResponseSerializer).exception_handler
    def get_extract(self, params: GetImport) -> Response:
        Importer.batch_for(params.batch_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(
            message=self.data_get, data=self._detail(params.batch_id, params.values_list)))

    @Common(response_handler=ImportBatchListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllImports) -> Response:
        mapper = ImportBatchUtils(columns_required=params.values_list)
        user = User.get_active(params.user_id)
        rows = ImportBatch.get_all(
            values=mapper.db_columns, ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key), filter_value=params.filter_value, search_key=params.search_key,
            from_date=params.from_date, to_date=params.to_date,
            created_by_id=None if user.role in MANAGER_ROLES else user.user_id,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @Common(response_handler=ImportRowListResponseSerializer).exception_handler
    def get_all_rows_extract(self, params: GetAllImportRows) -> Response:
        mapper = ImportRowUtils(columns_required=params.values_list)
        order = mapper.ordering_for(params.sort_by, False)
        if order not in (None, "row_number"):
            raise ValidationErrors([f"{Constants.sort_not_supported}: {params.sort_by}"])
        if params.filter_key:
            mapper.db_column_for(params.filter_key)  # an unknown name is refused as on every list
            raise ValidationErrors([Constants.rows_filter_not_supported])
        if params.search_key or params.from_date or params.to_date:
            raise ValidationErrors([Constants.rows_filter_not_supported])
        rows = Importer.rows(Importer.batch_for(params.batch_id, params.user_id))
        if params.state:
            rows = [row for row in rows if row["state"] == params.state]
        if params.is_descending:
            rows = rows[::-1]
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_rows, data=page_of(rows, mapper, params)))

    @staticmethod
    def _detail(batch_id: int, values: list[str] | None = None) -> dict:
        wanted = [value for value in values or [] if value != "suggestedMapping"]
        mapper = ImportBatchUtils(columns_required=wanted)
        data = {}
        if not values or wanted:
            data = mapper.mapper([ImportBatch.get(batch_id, mapper.db_columns)])[0]
        if not values or "suggestedMapping" in values:
            data["suggestedMapping"] = suggest_mapping(ImportBatch.get(batch_id, ["columns"])["columns"])
        return data
