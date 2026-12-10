from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.research.models import Recency, ResearchDepth
from tradepilot_apps.research.serializers.request.create.criteria import CreateCriteriaSerializer
from tradepilot_apps.research.serializers.request.delete.criteria import DeleteCriteriaSerializer
from tradepilot_apps.research.serializers.request.get.criteria import (
    GetAllCriteriaSerializer,
    GetCriteriaOptionsSerializer,
    GetCriteriaSerializer,
)
from tradepilot_apps.research.serializers.request.update.criteria import UpdateCriteriaSerializer
from tradepilot_apps.research.serializers.response.get.criteria import CriteriaOptionsResponseSerializer, CriteriaResponseSerializer
from tradepilot_apps.research.serializers.response.get_all.criteria import CriteriaListResponseSerializer
from tradepilot_apps.research.views.criteria import CriteriaView

CRITERIA_ID = OpenApiParameter(name="criteria_id", description="Criteria set id", required=True, type=OpenApiTypes.INT,
                               location=OpenApiParameter.QUERY)
CHANGERS = "Any signed-in user can read and use a set; only its creator, a MANAGER or an ADMIN changes or deletes it."


class CriteriaViewController:
    @staticmethod
    @extend_schema(
        summary="Save a research criteria set",
        description="Save which questions to answer, how deep to go, how recent events must be and which sources to use. Any signed-in "
        "user; the set is shared. Take the keys from `research/criteria/options/get/`. Keep web search or the website reader on. "
        "At the end of a run the evidence threshold opens a 'needs a second source' gap for fields resting on one kind of source. The name must be new (409 otherwise).",
        request=CreateCriteriaSerializer,
        responses=SwaggerPage.response(description="The new criteria set", response=CriteriaResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateCriteriaSerializer).validate
    def create(request: Request) -> Response:
        return CriteriaView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Update a research criteria set",
        description=f"Change a saved set. {CHANGERS} Send only what changes. Runs that already happened keep the choices they used.",
        request=UpdateCriteriaSerializer,
        responses=SwaggerPage.response(description="The updated criteria set", response=CriteriaResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateCriteriaSerializer).validate
    def update(request: Request) -> Response:
        return CriteriaView().update_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Delete a research criteria set",
        description=f"Deactivate a saved set. {CHANGERS} Runs that used it keep their copy of the choices.",
        parameters=[CRITERIA_ID],
        responses=SwaggerPage.response(description="Criteria set deactivated", response=EnvelopeSerializer),
    )
    @api_view(["DELETE"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=DeleteCriteriaSerializer).validate
    def delete(request: Request) -> Response:
        return CriteriaView().delete_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one research criteria set",
        description="One saved set. Any signed-in user. Use `values` to pick fields.",
        parameters=[CRITERIA_ID, *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The criteria set", response=CriteriaResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetCriteriaSerializer).validate
    def get(request: Request) -> Response:
        return CriteriaView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List research criteria sets",
        description="Saved sets, by name. Any signed-in user. `search_key` looks at the name; `depth`, `recency` and `created_by_id` filter. "
        "Sort with response field names.",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=["depth", "recency", "created_by_id"]),
                    OpenApiParameter(name="depth", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=list(ResearchDepth.values)),
                    OpenApiParameter(name="recency", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=list(Recency.values)),
                    OpenApiParameter(name="created_by_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="A page of criteria sets", response=CriteriaListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllCriteriaSerializer).validate
    def get_all(request: Request) -> Response:
        return CriteriaView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Choices for a research criteria form",
        description="The twelve questions, the depths with the calls a run may make at each, the evidence thresholds (`enforced` true: "
        "applied when a run ends), the recency windows and the sources with their current state. Any signed-in user.",
        parameters=[*SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The choices", response=CriteriaOptionsResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetCriteriaOptionsSerializer).validate
    def options(request: Request) -> Response:
        return CriteriaView().options_extract(params=request.params)
