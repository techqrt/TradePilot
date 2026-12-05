from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.intake.serializers.request.create.import_batch import CreateImportSerializer
from tradepilot_apps.intake.serializers.request.delete.import_batch import DeleteImportSerializer
from tradepilot_apps.intake.serializers.request.get.import_batch import (
    GetAllImportRowsSerializer, GetAllImportsSerializer, GetImportSerializer,
)
from tradepilot_apps.intake.serializers.request.update.import_batch import RunImportSerializer, UpdateImportMappingSerializer
from tradepilot_apps.intake.serializers.response.get.import_batch import ImportBatchResponseSerializer
from tradepilot_apps.intake.serializers.response.get_all.import_batch import ImportBatchListResponseSerializer, ImportRowListResponseSerializer
from tradepilot_apps.intake.services.import_fields import FIELDS
from tradepilot_apps.intake.services.importer import ROW_STATES
from tradepilot_apps.intake.views.import_batch import ImportView

BATCH_ID = OpenApiParameter(name="batch_id", description="Import id", required=True, type=OpenApiTypes.INT,
                            location=OpenApiParameter.QUERY)
WHO = "Only the person who uploaded the file, a MANAGER or an ADMIN."
UPLOAD_BODY = {"multipart/form-data": {"type": "object", "required": ["file"], "properties": {
    "file": {"type": "string", "format": "binary", "description": "A .csv (UTF-8) or .xlsx file; the first row names the columns"}}}}


class ImportViewController:
    @staticmethod
    @extend_schema(
        summary="Upload a file of companies",
        description="Send the file as multipart form data under `file`. The first sheet is read and its first row names the columns. "
        "At most 1,000 rows, 100 columns and the server's upload size (10 MB by default). Nothing is created yet. The answer lists "
        "the columns and a suggested mapping; nothing is mapped until it is saved.",
        request=UPLOAD_BODY,
        responses=SwaggerPage.response(description="The upload", response=ImportBatchResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @parser_classes([MultiPartParser])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateImportSerializer).validate
    def create(request: Request) -> Response:
        return ImportView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Save which column fills which field",
        description=f"`mapping` is {{field: column name}}. Fields: {', '.join(FIELDS)}. `company_name` is required; leave a field out "
        f"(or send an empty text) to skip it. Replaces the saved mapping. Only before the import is run. {WHO}",
        request=UpdateImportMappingSerializer,
        responses=SwaggerPage.response(description="The upload", response=ImportBatchResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateImportMappingSerializer).validate
    def update_mapping(request: Request) -> Response:
        return ImportView().update_mapping_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Run an import",
        description="Creates a company for every row without errors. A likely duplicate is skipped unless its row number is in "
        "`include_duplicate_rows`. The new companies belong to the person who uploaded the file. A contact, user-provided "
        "profile values and a note are added when mapped. Existing companies are never changed and no research is started. "
        f"Each row is saved on its own: if the request is cut off, send it again. {WHO}",
        request=RunImportSerializer,
        responses=SwaggerPage.response(description="The upload with its counts", response=ImportBatchResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=RunImportSerializer).validate
    def run(request: Request) -> Response:
        return ImportView().run_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Cancel an upload that was not run",
        description=f"Removes the upload and its stored rows for good. 409 once any row has been run. {WHO}",
        parameters=[BATCH_ID],
        responses=SwaggerPage.response(description="Upload removed", response=EnvelopeSerializer),
    )
    @api_view(["DELETE"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=DeleteImportSerializer).validate
    def delete(request: Request) -> Response:
        return ImportView().delete_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one import",
        description=f"The upload, its columns, saved and suggested mapping, status and counts. {WHO}",
        parameters=[BATCH_ID, *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The upload", response=ImportBatchResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetImportSerializer).validate
    def get(request: Request) -> Response:
        return ImportView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List past imports",
        description="Newest first. A SALES user sees their own uploads; a MANAGER or ADMIN sees all. `search_key` looks in the file name.",
        parameters=SwaggerPage.get_all_parameters(filter_keys=["status", "createdById"]),
        responses=SwaggerPage.response(description="A page of imports", response=ImportBatchListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllImportsSerializer).validate
    def get_all(request: Request) -> Response:
        return ImportView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Review the rows of an import",
        description="Every row in file order with where it stands. Before the run: READY, ERROR or DUPLICATE (same website, or same "
        "name and country, as an existing company or an earlier row). After it: IMPORTED, SKIPPED_ERROR, SKIPPED_DUPLICATE or FAILED. "
        f"409 until a mapping is saved. Only `state`, paging, `sort_order` and `values` apply. {WHO}",
        parameters=[
            BATCH_ID,
            OpenApiParameter(name="state", description="Only rows in this state", required=False, type=OpenApiTypes.STR,
                             location=OpenApiParameter.QUERY, enum=list(ROW_STATES)),
            *[p for p in SwaggerPage.get_all_parameters() if p.name in ("values", "page_num", "limit", "sort_order")],
        ],
        responses=SwaggerPage.response(description="A page of rows", response=ImportRowListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllImportRowsSerializer).validate
    def get_all_rows(request: Request) -> Response:
        return ImportView().get_all_rows_extract(params=request.params)
