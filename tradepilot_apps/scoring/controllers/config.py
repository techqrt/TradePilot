from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsAdminRole
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.scoring.models import ConfigStatus
from tradepilot_apps.scoring.serializers.request.get.scoring import GetAllConfigsSerializer, GetConfigSerializer
from tradepilot_apps.scoring.serializers.request.update.config import ActivateConfigSerializer
from tradepilot_apps.scoring.serializers.response.get.config import ConfigResponseSerializer
from tradepilot_apps.scoring.serializers.response.get_all.config import ConfigListResponseSerializer
from tradepilot_apps.scoring.views.config import ConfigView


class ConfigViewController:
    @staticmethod
    @extend_schema(
        summary="Get one scoring config",
        description="One scoring config with its weights, formula description, priority thresholds, minimum data rules and "
        "who approved it. Any signed-in user.",
        parameters=[OpenApiParameter(name="config_id", required=True, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The config", response=ConfigResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetConfigSerializer).validate
    def get(request: Request) -> Response:
        return ConfigView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List scoring configs",
        description="Every scoring config, newest version first. Exactly one can be ACTIVE; none is until an ADMIN activates "
        "a DRAFT. Sort with response field names (configId, version, status, approvedAt, createdAt); filter_key: status.",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["status"]),
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[value.value for value in ConfigStatus]),
        ],
        responses=SwaggerPage.response(description="A page of configs", response=ConfigListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllConfigsSerializer).validate
    def get_all(request: Request) -> Response:
        return ConfigView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Activate a scoring config",
        description="ADMIN only (403 otherwise). Makes a DRAFT config ACTIVE and retires the one that was active; the "
        "approver and time are the signed-in ADMIN and now. 404 when the config does not exist; 409 when it is not a DRAFT, "
        "its weights do not add up to 100 or it has no formula description. An activated config is never edited again.",
        request=ActivateConfigSerializer,
        responses=SwaggerPage.response(description="The config after activation", response=ConfigResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAdminRole])
    @SerializerValidations(serializer=ActivateConfigSerializer).validate
    def activate(request: Request) -> Response:
        return ConfigView().activate_extract(params=request.params)
