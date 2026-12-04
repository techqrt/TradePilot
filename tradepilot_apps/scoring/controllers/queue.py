from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.scoring.serializers.request.get.queue import GetAllQueueSerializer, GetQueueSummarySerializer
from tradepilot_apps.scoring.serializers.response.get.queue import QueueSummaryResponseSerializer
from tradepilot_apps.scoring.serializers.response.get_all.queue import QueueListResponseSerializer
from tradepilot_apps.scoring.services.queue import STATES
from tradepilot_apps.scoring.views.queue import QueueView


def query(name: str, description: str, kind=OpenApiTypes.STR, enum=None) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=False, type=kind, enum=enum, location=OpenApiParameter.QUERY)


FILTERS = [
    query("category", "Main product category containing this text"), query("country_code", "Only this country (two letters)"),
    query("owner_id", "Only companies of this sales owner", OpenApiTypes.INT),
]


class QueueViewController:
    @staticmethod
    @extend_schema(
        summary="List the scoring queue",
        description="Every active company with its current score or none yet. The current score is the latest manual one, else "
        "the latest system one; the system score is shown beside it. `state` is SCORED when the current score has an overall "
        "number, else PENDING. Any signed-in user. `search_key` looks at the name, domain and aliases; `state`, `category`, "
        "`owner_id` and `country_code` combine. `sort_by`: displayName, currentScore or scoredAt; unknown values come last. "
        "`filter_key` is not used here. For a CSV export, read every page (limit up to 100).",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=[]), query("state", "Scored or pending", enum=list(STATES)), *FILTERS],
        responses=SwaggerPage.response(description="A page of the queue", response=QueueListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllQueueSerializer).validate
    def get_all(request: Request) -> Response:
        return QueueView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Totals of the scoring queue",
        description="Companies, how many are scored and pending, and the average current score (null when nothing is scored). "
        "Any signed-in user.",
        parameters=[query("search_key", "Name, domain or alias"), *FILTERS],
        responses=SwaggerPage.response(description="Totals", response=QueueSummaryResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetQueueSummarySerializer).validate
    def summary(request: Request) -> Response:
        return QueueView().summary_extract(params=request.params)
