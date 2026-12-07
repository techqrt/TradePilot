from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.research.serializers.request.get.source import GetAllSourcesSerializer
from tradepilot_apps.research.serializers.response.get_all.source import SourceListResponseSerializer
from tradepilot_apps.research.services.sources import STATES
from tradepilot_apps.research.views.source import SourceView


class SourceViewController:
    @staticmethod
    @extend_schema(
        summary="List research sources and their status",
        description="The sources research can use, with their real state. `state`: AVAILABLE (set up and switched on), DISABLED "
        "(set up, switched off by an ADMIN in the admin site), NEEDS_SETUP (the server has no key or address for it) or NO_ADAPTER "
        "(nothing is built for it yet). Enabled, verified, rate limit, terms link and licence notes come from the stored provider "
        "settings; calls and the last call date from the call log. A key is never returned. Read-only; any signed-in user. "
        "`search_key` looks at the name and description; `sort_by` only takes `name`; `filter_key` is not used here.",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=[]),
                    OpenApiParameter(name="state", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=list(STATES))],
        responses=SwaggerPage.response(description="A page of sources", response=SourceListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllSourcesSerializer).validate
    def get_all(request: Request) -> Response:
        return SourceView().get_all_extract(params=request.params)
