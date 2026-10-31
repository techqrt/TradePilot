from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.models import FieldModule
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.dictionary.models import DictionaryStatus, OwnerType
from tradepilot_apps.dictionary.serializers.request.get.field import GetAllFieldsSerializer, GetFieldSerializer
from tradepilot_apps.dictionary.serializers.response.get.field import FieldResponseSerializer
from tradepilot_apps.dictionary.serializers.response.get_all.field import FieldListResponseSerializer
from tradepilot_apps.dictionary.views.field import FieldView


def _choice_parameter(name: str, description: str, choices) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=False, type=OpenApiTypes.STR,
                            location=OpenApiParameter.QUERY, enum=[choice.value for choice in choices])


class FieldViewController:
    @staticmethod
    @extend_schema(
        summary="Get one field definition",
        description="Get one dictionary field, by `field_definition_id` or by `field_key` (the key returns the live "
        "version: the APPROVED one, otherwise the DRAFT). Send exactly one of the two. The dictionary is read-only "
        "here; an ADMIN approves rows in the admin site.",
        parameters=[
            OpenApiParameter(name="field_definition_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="field_key", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY),
            *SwaggerPage.get_parameters(),
        ],
        responses=SwaggerPage.response(description="The field", response=FieldResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetFieldSerializer).validate
    def get(request: Request) -> Response:
        return FieldView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List field definitions",
        description="List dictionary fields. Deprecated versions are left out unless `dictionary_status=DEPRECATED` is "
        "asked for. `search_key` looks at the key and the label. Sort and filter with response field names "
        "(sort_by: sortOrder, fieldKey, label, module, ownerType, dictionaryStatus, version; filter_key: module, "
        "ownerType, dictionaryStatus, dataType, cardinality, fieldKey).",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["module", "ownerType", "dictionaryStatus", "dataType", "cardinality", "fieldKey"]),
            _choice_parameter("module", "Only fields of this module", FieldModule),
            _choice_parameter("owner_type", "Only fields with this owner", OwnerType),
            _choice_parameter("dictionary_status", "Only fields with this status", DictionaryStatus),
        ],
        responses=SwaggerPage.response(description="A page of fields", response=FieldListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllFieldsSerializer).validate
    def get_all(request: Request) -> Response:
        return FieldView().get_all_extract(params=request.params)
