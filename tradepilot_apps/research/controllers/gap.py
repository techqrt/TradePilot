from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.research.models import GapReason, GapStatus
from tradepilot_apps.research.serializers.request.get.gap import GetAllGapsSerializer
from tradepilot_apps.research.serializers.request.update.gap import CloseGapSerializer
from tradepilot_apps.research.serializers.response.get.gap import GapResponseSerializer
from tradepilot_apps.research.serializers.response.get_all.gap import GapListResponseSerializer
from tradepilot_apps.research.views.gap import GapView


class GapViewController:
    @staticmethod
    @extend_schema(
        summary="List research gaps",
        description="The Research Gap List: what is still unknown about a company and why (unknown, ambiguous, "
        "restricted, conflicting, unavailable, below the confidence threshold, needs verification), newest first. "
        "Gaps of a deactivated company are never returned (404 when company_id points at one). "
        "`search_key` looks in the description. Sort with response field names (gapId, createdAt, reason, status); "
        "filter_key: status, reason, companyId, fieldKey.",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["status", "reason", "companyId", "fieldKey"]),
            OpenApiParameter(name="company_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[status.value for status in GapStatus]),
            OpenApiParameter(name="reason", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[reason.value for reason in GapReason]),
            OpenApiParameter(name="field_key", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY),
        ],
        responses=SwaggerPage.response(description="A page of research gaps", response=GapListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllGapsSerializer).validate
    def get_all(request: Request) -> Response:
        return GapView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Close, set aside or reopen a research gap",
        description="Set a gap to RESOLVED, WONT_RESOLVE or back to OPEN, with a required `note`. The gap is kept. "
        "Company creator, sales owner, MANAGER or ADMIN. Research does not raise a WONT_RESOLVE gap again for the same "
        "field and reason. 409 when the gap already has that status, or reopening would duplicate an open gap.",
        request=CloseGapSerializer,
        responses=SwaggerPage.response(description="The gap", response=GapResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CloseGapSerializer).validate
    def close(request: Request) -> Response:
        return GapView().close_extract(params=request.params)
