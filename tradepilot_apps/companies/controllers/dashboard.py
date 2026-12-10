from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.dashboard import GetDashboardSerializer
from tradepilot_apps.companies.serializers.response.get.dashboard import DashboardResponseSerializer
from tradepilot_apps.companies.views.dashboard import DashboardView


class DashboardViewController:
    @staticmethod
    @extend_schema(
        summary="Dashboard totals",
        description="Figures worked out from the records when asked, nothing stored. Any signed-in user. Prospects (active "
        "companies, and the change since the first of this month), high-intent buyers (current score at or above the HIGH "
        "threshold of the active scoring configuration; null without one), pipeline totals (`open` = every stage except Won and "
        "Lost, then each stage as on `pipeline/summary/get/`), the top `top` priority accounts by current score, the newest "
        "`top` prospects, contacts, open and overdue follow-ups, waiting suggestions, and companies created in the last 30 days "
        "by lead source (the `internal.lead_source` sales field). Unknown is null, never 0. Trade figures are not available.",
        parameters=[
            OpenApiParameter(name="top", description="How many priority accounts and recent prospects (1 to 20, default 5)", required=False,
                             type=int, location=OpenApiParameter.QUERY),
        ],
        responses=SwaggerPage.response(description="Dashboard totals", response=DashboardResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetDashboardSerializer).validate
    def get(request: Request) -> Response:
        return DashboardView().get_extract(params=request.params)
