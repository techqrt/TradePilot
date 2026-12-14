from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.workflow import GetWorkflowSerializer
from tradepilot_apps.companies.serializers.response.get.workflow import WorkflowResponseSerializer
from tradepilot_apps.companies.views.workflow import WorkflowView


class WorkflowViewController:
    @staticmethod
    @extend_schema(
        summary="Workflow stage counts",
        description="Counts for the eight stages of the lead intelligence workflow page, worked out from the records when asked, "
        "nothing stored. Any signed-in user; every count is across all active companies. Each count is the one the stage's own "
        "screen shows: Tanshu setup (capabilities, profile saved), user import (batches, rows imported), entity resolution "
        "(resolved, needs review, no candidates), research criteria (saved), source enrichment (active runs, companies "
        "researched or never researched, runs finished in the last 30 days), evidence (open conflicts and gaps), opportunity "
        "scoring (scored, pending, average) and sales action (open and overdue follow-ups, waiting suggestions, open pipeline). "
        "Counts only: there is no stage 'done' flag or percentage.",
        responses=SwaggerPage.response(description="Workflow stage counts", response=WorkflowResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetWorkflowSerializer).validate
    def get(request: Request) -> Response:
        return WorkflowView().get_extract(params=request.params)
