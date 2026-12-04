from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.research.models import RunLane, RunStatus
from tradepilot_apps.research.serializers.request.create.run import CreateRunSerializer
from tradepilot_apps.research.serializers.request.get.run import GetAllRunsSerializer, GetRunSerializer
from tradepilot_apps.research.serializers.request.update.run import CancelRunSerializer
from tradepilot_apps.research.serializers.response.get.run import RunResponseSerializer
from tradepilot_apps.research.serializers.response.get_all.run import RunListResponseSerializer
from tradepilot_apps.research.views.run import RunView

CHANGE_RIGHT = "Only the company's creator, its sales owner, a MANAGER or an ADMIN (403 otherwise)."


class RunViewController:
    @staticmethod
    @extend_schema(
        summary="Start a research run",
        description=f"Ask for one AI research pass on a company. {CHANGE_RIGHT} Answers 201 with the new run; the work then "
        "happens in the background, so poll `run/get`. 409 when the company already has an active run, when research cannot "
        "start now (the message says why: no key, no queue, provider not enabled) or when a daily limit is reached. "
        "`identity_override_reason` lets the run go on although the identity is below 95; it is kept on the run.",
        request=CreateRunSerializer,
        responses=SwaggerPage.response(description="The new run", response=RunResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateRunSerializer).validate
    def create(request: Request) -> Response:
        return RunView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one research run",
        description="One run with its status, stop reason, calls used against its budget, every step in order (status, "
        "attempts, whether it added evidence, a short failure code) and an estimated cost at list price. Any signed-in user. "
        "STOPPED_THRESHOLDS_MET means every planned step finished, whatever the identity confidence. `groundedQueriesUsed` counts "
        "calls that were allowed to search; `cost.searches` counts the searches that actually ran (the paid ones).",
        parameters=[OpenApiParameter(name="run_id", required=True, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The run", response=RunResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetRunSerializer).validate
    def get(request: Request) -> Response:
        return RunView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List research runs",
        description="Research runs, newest first (no steps; use `run/get` for those). Runs of a deactivated company are never "
        "returned (404 when company_id points at one). Sort with response field names (runId, createdAt, status, queriesUsed); "
        "filter_key: status, lane, companyId, requestedById. `search_key` looks at the company name; `from_date` and `to_date` "
        "at when the run was asked for.",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["status", "lane", "companyId", "requestedById"]),
            OpenApiParameter(name="company_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[value.value for value in RunStatus]),
            OpenApiParameter(name="lane", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[value.value for value in RunLane]),
        ],
        responses=SwaggerPage.response(description="A page of runs", response=RunListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllRunsSerializer).validate
    def get_all(request: Request) -> Response:
        return RunView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Cancel a research run",
        description="Stop an active run. Steps that never started are skipped; evidence already stored stays. 409 when the run "
        "has already ended. Allowed for the person who requested it, the company's sales owner, a MANAGER or an ADMIN.",
        request=CancelRunSerializer,
        responses=SwaggerPage.response(description="The run after cancelling", response=RunResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CancelRunSerializer).validate
    def cancel(request: Request) -> Response:
        return RunView().cancel_extract(params=request.params)
